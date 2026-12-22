"""PDF receipts: who can download them, GST tax invoice, WhatsApp receipt with the PDF attached (cable and
broadband, instead of the SMS receipt), and that nothing from the customer's data can inject into the PDF."""
from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from billing import packs, receipt_pdf
from billing.models import Bill
from billing.services import cancel_payment, get_or_create_bill, record_payment
from core.permissions import Roles
from customers.models import CustomerAddon, Plan
from notifications.models import SmsMessage
from notifications.services import process_outbox

from .helpers import client_for, first_of_this_month, make_customer, make_org, make_plans, make_user



def portal_client(mobile, box):
    r = APIClient().post("/api/customer/auth/login", {"mobile": mobile, "box_number": box}, format="json")
    c = APIClient()
    c.credentials(HTTP_AUTHORIZATION=f"Bearer {r.json()['access']}")
    return c


class Base:
    def make(self, code, **org_kw):
        cache.clear()
        self.today = timezone.localdate()
        org_kw.setdefault("require_checkin_for_collection", False)
        org_kw.setdefault("require_gps_for_collection", False)
        self.org = make_org(code, sms_credits=20, **org_kw)
        self.cable, self.net = make_plans(self.org)
        self.owner = make_user(f"{code.lower()}_owner", Roles.OWNER, self.org)
        self.agent = make_user(f"{code.lower()}_agent", Roles.AGENT, self.org)
        self.agent2 = make_user(f"{code.lower()}_agent2", Roles.AGENT, self.org)
        self.cust = make_customer(self.org, self.cable, mobile="9000000701", name="Ravi <b>Kumar</b>", stb_number="STB701")
        self.bill = get_or_create_bill(self.cust, first_of_this_month())
        self.pay = record_payment(user=self.agent, customer=self.cust, amount=self.bill.balance, method="cash",
                                  bill=self.bill)


class DownloadTests(Base, TestCase):
    def setUp(self):
        self.make("RP1")

    def test_owner_and_collecting_agent_get_the_pdf(self):
        for user in (self.owner, self.agent):
            r = client_for(user).get(f"/api/payments/{self.pay.id}/receipt-pdf")
            self.assertEqual(r.status_code, 200, r.content[:200])
            self.assertEqual(r["Content-Type"], "application/pdf")
            self.assertTrue(r.content.startswith(b"%PDF"))
            self.assertIn(f'filename="Receipt-{self.pay.receipt_no}.pdf"', r["Content-Disposition"])
            self.assertIn("no-store", r["Cache-Control"])

    def test_other_agent_and_other_operator_cannot(self):
        self.assertEqual(client_for(self.agent2).get(f"/api/payments/{self.pay.id}/receipt-pdf").status_code, 404)
        org2 = make_org("RP1B")
        owner2 = make_user("rp1b_owner", Roles.OWNER, org2)
        self.assertEqual(client_for(owner2).get(f"/api/payments/{self.pay.id}/receipt-pdf").status_code, 404)
        self.assertEqual(APIClient().get(f"/api/payments/{self.pay.id}/receipt-pdf").status_code, 401)

    def test_customer_gets_only_their_own(self):
        c = portal_client("9000000701", "STB701")
        r = c.get(f"/api/customer/payments/{self.pay.id}/receipt.pdf")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.content.startswith(b"%PDF"))
        other = make_customer(self.org, self.cable, mobile="9000000702", name="Other", stb_number="STB702")
        ob = get_or_create_bill(other, first_of_this_month())
        op = record_payment(user=self.agent, customer=other, amount=ob.balance, method="cash", bill=ob)
        self.assertEqual(c.get(f"/api/customer/payments/{op.id}/receipt.pdf").status_code, 404)
        # a staff token is not a customer token
        staff = client_for(self.owner)
        self.assertIn(staff.get(f"/api/customer/payments/{self.pay.id}/receipt.pdf").status_code, (401, 403))

    def test_customer_html_in_names_is_escaped(self):
        html = receipt_pdf.render_to_string("billing/receipt_pdf.html", receipt_pdf.context(self.pay, "en"))
        self.assertIn("Ravi &lt;b&gt;Kumar&lt;/b&gt;", html)
        self.assertNotIn("<b>Kumar</b>", html)

    def test_mobile_and_box_masked(self):
        ctx = receipt_pdf.context(self.pay, "ta")
        self.assertEqual(ctx["mobile"], "•••••• 0701")
        self.assertNotIn("9000000701", receipt_pdf.render_to_string("billing/receipt_pdf.html", ctx))
        self.assertEqual(ctx["title"], receipt_pdf.LABELS["ta"]["receipt"])     # no GSTIN: plain receipt

    def test_cancelled_receipt_says_so(self):
        cancel_payment(user=self.owner, payment=self.pay, reason="test")
        self.pay.refresh_from_db()
        self.assertTrue(receipt_pdf.context(self.pay, "en")["cancelled"])


class TaxInvoiceTests(Base, TestCase):
    def setUp(self):
        self.make("RP2", gstin="33ABCDE1234F1Z5")

    def test_gst_split_adds_up(self):
        cust = make_customer(self.org, self.net, mobile="9000000703", name="Net", stb_number="ONU703",
                             valid_until=self.today + timedelta(days=3))
        sun = Plan.objects.create(organization=self.org, provider="", name="Sun NXT", category="internet",
                                  price=Decimal("299"), validity_days=90, is_addon=True)
        addon = CustomerAddon.objects.create(organization=self.org, customer=cust, plan=sun,
                                             valid_until=self.today + timedelta(days=2))
        pays = packs.collect(user=self.agent, customer=cust, keys=["main", f"addon-{addon.id}"], method="cash")
        ctx = receipt_pdf.context(pays[0], "en")
        self.assertEqual(ctx["title"], "Tax Invoice")
        total = Decimal(ctx["total"].replace(",", ""))
        parts = sum(Decimal(ctx["tax"][k].replace(",", "")) for k in ("taxable", "cgst", "sgst"))
        self.assertEqual(parts, total)
        self.assertEqual(total, cust.plan.final_price + Decimal("299"))
        self.assertEqual(len(ctx["lines"]), 2)                                     # both packs on one PDF
        # the receipt shows the date each pack was renewed to (stored on the bill)
        b = Bill.objects.get(addon=addon)
        self.assertEqual(b.renewed_to, self.today + timedelta(days=2 + 90))
        self.assertIn(receipt_pdf._day(b.renewed_to), [ln["detail_value"] for ln in ctx["lines"]])


@override_settings(WHATSAPP_BACKEND="console")
class WhatsAppPdfTests(Base, TestCase):
    def setUp(self):
        self.make("RP3", whatsapp_customers_enabled=True, customer_whatsapp_enabled=True)

    def test_cable_receipt_on_whatsapp_instead_of_sms_with_pdf(self):
        rows = SmsMessage.objects.filter(customer=self.cust)
        self.assertEqual(list(rows.values_list("channel", flat=True)), ["whatsapp"])   # no SMS receipt
        msg = rows.get()
        self.assertEqual(msg.params[2], f"GTPL Basic ({self.bill.period:%b %Y})")
        sent = {}

        def fake_send(to, template, lang, params, document=None, **kw):
            sent.update(template=template, document=document)
            return "wamid.1"

        with mock.patch("core.whatsapp.send_template", side_effect=fake_send), \
                mock.patch("core.whatsapp.upload_pdf", return_value="media-1") as up:
            gateway = mock.Mock()
            self.assertEqual(process_outbox(gateway=gateway)["sent"], 1)
        gateway.send.assert_not_called()
        pdf_bytes, name = up.call_args[0]
        self.assertTrue(pdf_bytes.startswith(b"%PDF"))
        self.assertEqual(sent["document"], ("media-1", f"Receipt-{self.pay.receipt_no}.pdf"))
        self.org.refresh_from_db()
        msg.refresh_from_db()
        self.assertEqual(msg.status, SmsMessage.Status.SENT)
        self.assertTrue(msg.billed_as)                                              # 1 SMS (free first)

    def test_cancelled_before_sending_is_not_sent(self):
        cancel_payment(user=self.owner, payment=self.pay, reason="wrong customer")
        with mock.patch("core.whatsapp.send_template") as send:
            process_outbox(gateway=mock.Mock())
        send.assert_not_called()
        self.assertEqual(SmsMessage.objects.get(customer=self.cust).status, SmsMessage.Status.FAILED)
        self.org.refresh_from_db()
        self.assertEqual(self.org.sms_credits, 20)

    def test_operator_switch_off_means_sms(self):
        self.org.customer_whatsapp_enabled = False
        self.org.save()
        b2 = get_or_create_bill(self.cust, (first_of_this_month() + timedelta(days=32)).replace(day=1))
        record_payment(user=self.agent, customer=self.cust, amount=b2.balance, method="cash", bill=b2)
        self.assertEqual(SmsMessage.objects.filter(customer=self.cust, channel="sms").count(), 1)

    def test_reminders_stay_broadband_only(self):
        from notifications.customer_whatsapp import wants_whatsapp, wants_whatsapp_receipt

        self.assertTrue(wants_whatsapp_receipt(self.cust))
        self.assertFalse(wants_whatsapp(self.cust))

    def test_pdf_unavailable_fails_message_without_charge(self):
        with mock.patch("billing.receipt_pdf.render", side_effect=receipt_pdf.PdfUnavailable("no pango")):
            process_outbox(gateway=mock.Mock())
        msg = SmsMessage.objects.get(customer=self.cust)
        self.assertNotEqual(msg.status, SmsMessage.Status.SENT)
        self.org.refresh_from_db()
        self.assertEqual(self.org.sms_credits, 20)

"""Superadmin clears one operator's customer data from the Django admin (orgs/clear_data.py)."""
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings

from billing import online
from billing.models import Bill, CashHandover, OnlineOrder, PaySticker, Payment
from billing.services import get_or_create_bill, record_payment
from complaints.models import Complaint, ComplaintUpdate
from core.models import AuditLog, DailySummary
from core.permissions import Roles
from customers.models import Area, Customer, Plan
from inventory.models import Sale, StockItem, StockUnit
from notifications.models import SmsMessage
from orgs import clear_data

from .helpers import first_of_this_month, make_customer, make_org, make_plans, make_user


def fill(org, tag, agent, owner):
    cable, _ = make_plans(org)
    custs = [make_customer(org, cable, mobile=f"90000{tag}{i:03d}", name=f"C{i}") for i in range(3)]
    for c in custs:
        bill = get_or_create_bill(c, first_of_this_month())
        record_payment(user=agent, customer=c, amount=Decimal("100"), method="cash", bill=bill)
    c0 = custs[0]
    OnlineOrder.objects.create(organization=org, order_id=f"lcp-{tag}-x", customer=c0,
                               bill=c0.bills.first(), amount=Decimal("130"), merchant_id="M", status="paid")
    CashHandover.objects.create(organization=org, agent=agent, amount=Decimal("100"), received_by=owner)
    comp = Complaint.objects.create(organization=org, ticket_no=f"T{tag}", customer=c0)
    ComplaintUpdate.objects.create(organization=org, complaint=comp, action="note") if hasattr(
        ComplaintUpdate, "organization") else ComplaintUpdate.objects.create(complaint=comp, action="note")
    item = StockItem.objects.create(organization=org, name="Set-top box")
    StockUnit.objects.create(organization=org, item=item, serial=f"SN{tag}", customer=c0)
    Sale.objects.create(organization=org, invoice_no=f"S{tag}", customer=c0, customer_name=c0.name,
                        created_by=owner)
    first, _ = online.create_batch(1, organization=org)
    s = PaySticker.objects.get(number=first)
    online.link_sticker(user=agent, customer=c0, code=s.code)
    SmsMessage.objects.create(organization=org, customer=c0, to_mobile=c0.mobile, kind="receipt", body="hi", status="sent",
                              dedupe_key=f"k{tag}")
    DailySummary.objects.create(organization=org, date=first_of_this_month(), data={})
    return custs


@override_settings(DJANGO_ADMIN_URL="admin/")
class ClearOrgDataTests(TestCase):
    def setUp(self):
        self.org = make_org("CLR", require_gps_for_collection=False, require_checkin_for_collection=False)
        self.keep = make_org("KEEP", require_gps_for_collection=False, require_checkin_for_collection=False)
        self.owner = make_user("clr_owner", Roles.OWNER, self.org)
        self.agent = make_user("clr_agent", Roles.AGENT, self.org)
        k_owner = make_user("keep_owner", Roles.OWNER, self.keep)
        k_agent = make_user("keep_agent", Roles.AGENT, self.keep)
        fill(self.org, "1", self.agent, self.owner)
        fill(self.keep, "2", k_agent, k_owner)
        self.admin = get_user_model().objects.create_superuser("root", password="Root@12345!x")
        self.client.force_login(self.admin)

    def post(self, **extra):
        return self.client.post("/admin/orgs/organization/", {
            "action": "clear_customer_data", "_selected_action": [self.org.pk], **extra}, follow=True)

    def test_confirm_page_then_wrong_code_then_clear(self):
        r = self.post()
        self.assertContains(r, "Clear customer data: ")
        self.assertContains(r, "3 customers")
        self.assertContains(r, "really paid")                        # warns about the paid online order
        self.assertEqual(Customer.objects.filter(organization=self.org).count(), 3)

        r = self.post(confirm_code="WRONG")
        self.assertContains(r, "Nothing was deleted")
        self.assertEqual(Customer.objects.filter(organization=self.org).count(), 3)

        sms_before = SmsMessage.objects.filter(organization=self.org).count()
        r = self.post(confirm_code="clr")                            # case doesn't matter
        self.assertContains(r, "deleted 3 customers")
        o = self.org
        for model in (Customer, Bill, Payment, OnlineOrder, CashHandover, Complaint, DailySummary):
            self.assertFalse(model.objects.filter(organization=o).exists(), model.__name__)
        self.assertFalse(ComplaintUpdate.objects.filter(complaint__organization=o).exists())
        # Kept, unlinked
        self.assertEqual(PaySticker.objects.filter(organization=o, customer__isnull=True).count(), 1)
        self.assertEqual(StockUnit.objects.filter(organization=o, customer__isnull=True).count(), 1)
        sale = Sale.objects.get(organization=o)
        self.assertIsNone(sale.customer)
        self.assertEqual(sale.customer_name, "C0")
        self.assertEqual(SmsMessage.objects.filter(organization=o).count(), sms_before)   # SMS log kept
        self.assertFalse(SmsMessage.objects.filter(organization=o, customer__isnull=False).exists())
        # Setup untouched
        self.assertTrue(Plan.objects.filter(organization=o).exists())
        self.assertTrue(Area.objects.filter(organization=o).exists())
        self.assertTrue(get_user_model().objects.filter(username="clr_owner").exists())
        self.assertTrue(AuditLog.objects.filter(action="customer_data_cleared").exists())
        # The other operator is untouched
        k = self.keep
        self.assertEqual(Customer.objects.filter(organization=k).count(), 3)
        self.assertEqual(Payment.objects.filter(organization=k).count(), 3)
        self.assertEqual(PaySticker.objects.filter(organization=k, customer__isnull=False).count(), 1)

    def test_refused_while_a_payment_is_open(self):
        order = OnlineOrder.objects.filter(organization=self.org).first()
        OnlineOrder.objects.filter(pk=order.pk).update(status="refund_pending")   # a customer is owed money
        r = self.post(confirm_code="CLR")
        self.assertContains(r, "Nothing was deleted")
        self.assertEqual(Customer.objects.filter(organization=self.org).count(), 3)
        OnlineOrder.objects.filter(pk=order.pk).update(status="refunded")
        SmsMessage.objects.create(organization=self.org, to_mobile="9000000000", kind="receipt", body="x",
                                  status="pending")
        self.post(confirm_code="CLR")
        self.assertEqual(Customer.objects.filter(organization=self.org).count(), 0)
        self.assertFalse(SmsMessage.objects.filter(organization=self.org, status="pending").exists())

    def test_one_operator_at_a_time(self):
        r = self.client.post("/admin/orgs/organization/", {
            "action": "clear_customer_data", "_selected_action": [self.org.pk, self.keep.pk]}, follow=True)
        self.assertContains(r, "Select exactly one operator")
        self.assertEqual(Customer.objects.count(), 6)

    def test_counts_match(self):
        c = clear_data.counts(self.org)
        self.assertEqual((c["customers"], c["bills"], c["receipts"], c["paid_online_orders"]), (3, 3, 3, 1))

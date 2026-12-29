"""Broadband packs (main plan + OTT / IPTV add-ons, each with its own expiry), paying several together
(cash by the agent, online by sticker / personal link / customer app), WhatsApp to broadband customers,
and the owner's follow-up lists."""
from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from billing import online, packs
from billing.models import Bill, OnlineOrder, Payment, PaySticker
from billing.services import cancel_payment, record_payment
from core.permissions import Roles
from customers.models import CustomerAddon, Plan
from notifications.customer_whatsapp import queue_renew_reminders
from notifications.models import SmsMessage
from notifications.services import process_outbox

from .helpers import client_for, make_customer, make_org, make_plans, make_user
from .test_online_pay import PARTNER, FakeCashfree


def addon_plan(org, name, price, days):
    return Plan.objects.create(organization=org, provider="", name=name, category="internet", price=Decimal(price),
                               validity_days=days, is_addon=True)


class PackSetup:
    def make(self, code="PK1", **org_kw):
        cache.clear()
        self.today = timezone.localdate()
        org_kw.setdefault("require_checkin_for_collection", False)
        org_kw.setdefault("require_gps_for_collection", False)
        self.org = make_org(code, sms_credits=20, **org_kw)
        self.cable, self.net = make_plans(self.org)
        self.sun = addon_plan(self.org, "Sun NXT", "299", 90)
        self.iptv = addon_plan(self.org, "IPTV Gold", "150", 30)
        self.owner = make_user(f"{code.lower()}_owner", Roles.OWNER, self.org)
        self.agent = make_user(f"{code.lower()}_agent", Roles.AGENT, self.org)
        self.cust = make_customer(self.org, self.net, mobile="9000000601", name="Kavitha", stb_number="ONU601",
                                  valid_until=self.today + timedelta(days=5))
        self.sun_addon = CustomerAddon.objects.create(organization=self.org, customer=self.cust, plan=self.sun,
                                                      valid_until=self.today + timedelta(days=3))
        self.iptv_addon = CustomerAddon.objects.create(organization=self.org, customer=self.cust, plan=self.iptv,
                                                       valid_until=self.today + timedelta(days=40))


class PackListTests(PackSetup, TestCase):
    def setUp(self):
        self.make()

    def test_each_pack_has_its_own_expiry_and_only_near_ones_are_ticked(self):
        items = {i["key"]: i for i in packs.packs(self.cust, self.today)}
        main, sun, iptv = items["main"], items[f"addon-{self.sun_addon.id}"], items[f"addon-{self.iptv_addon.id}"]
        self.assertTrue(main["payable"] and main["selected"])
        self.assertEqual(main["renews_to"], self.today + timedelta(days=5 + self.cust.validity_days()))
        self.assertTrue(sun["payable"])
        self.assertEqual(sun["amount"], Decimal("299"))
        self.assertEqual(sun["renews_to"], self.today + timedelta(days=3 + 90))       # 3-month pack, no days lost
        self.assertFalse(iptv["payable"])                                             # 40 days left: not yet

    def test_only_sun_nxt_expiring(self):
        self.cust.valid_until = self.today + timedelta(days=60)
        self.cust.save()
        items = [i for i in packs.packs(self.cust, self.today) if i["selected"]]
        self.assertEqual([i["key"] for i in items], [f"addon-{self.sun_addon.id}"])
        bills = packs.bills_for(self.cust)
        self.assertEqual(len(bills), 1)
        self.assertEqual(bills[0].addon, self.sun_addon)

    def test_main_plan_validity_from_plan(self):
        self.net.validity_days = 180
        self.net.save()
        self.cust.refresh_from_db()
        self.assertEqual(self.cust.validity_days(), 180)

    def test_cannot_pick_a_pack_far_from_expiry(self):
        with self.assertRaises(packs.NotPayable):
            packs.bills_for(self.cust, [f"addon-{self.iptv_addon.id}"])
        with self.assertRaises(packs.NotPayable):
            packs.bills_for(self.cust, ["addon-999999"])

    def test_addon_bill_does_not_disturb_main_bill(self):
        packs.bills_for(self.cust, [f"addon-{self.sun_addon.id}"])
        self.assertEqual(Bill.objects.filter(customer=self.cust, addon__isnull=True).count(), 0)
        packs.bills_for(self.cust, ["main", f"addon-{self.sun_addon.id}"])
        self.assertEqual(Bill.objects.filter(customer=self.cust, addon__isnull=True).count(), 1)
        self.assertEqual(Bill.objects.filter(customer=self.cust, addon=self.sun_addon).count(), 1)  # reused


class CashTogetherTests(PackSetup, TestCase):
    def setUp(self):
        self.make("PK2")

    @override_settings(SMS_INTERNET_ENABLED=True)
    def test_agent_collects_two_packs_one_group(self):
        self.org.internet_payment_sms_enabled = True
        self.org.save()
        keys = ["main", f"addon-{self.sun_addon.id}"]
        r = client_for(self.agent).post(f"/api/customers/{self.cust.id}/packs",
                                        {"packs": keys, "method": "cash"}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        body = r.json()
        price = self.cust.monthly_amount()
        self.assertEqual(Decimal(body["total"]), price + Decimal("299"))
        pays = Payment.objects.filter(group_ref=body["group_ref"])
        self.assertEqual(pays.count(), 2)
        self.cust.refresh_from_db()
        self.sun_addon.refresh_from_db()
        self.iptv_addon.refresh_from_db()
        self.assertEqual(self.cust.valid_until, self.today + timedelta(days=5 + self.cust.validity_days()))
        self.assertEqual(self.sun_addon.valid_until, self.today + timedelta(days=3 + 90))
        self.assertEqual(self.iptv_addon.valid_until, self.today + timedelta(days=40))   # untouched
        # one receipt SMS for the group, not two
        self.assertEqual(SmsMessage.objects.filter(customer=self.cust, kind="payment_receipt").count(), 1)

        # the receipt page lists both packs and the total
        first = pays.order_by("id").first()
        v = APIClient().get(f"/api/receipts/verify/{first.verify_code}").json()
        self.assertEqual(len(v["packs"]), 2)
        self.assertEqual(Decimal(v["total"]), price + Decimal("299"))

        # can't collect the same packs again right away
        r2 = client_for(self.agent).post(f"/api/customers/{self.cust.id}/packs",
                                         {"packs": [f"addon-{self.sun_addon.id}"], "method": "cash"}, format="json")
        self.assertEqual(r2.status_code, 400)

    def test_cancel_addon_payment_restores_expiry(self):
        bill = packs.bills_for(self.cust, [f"addon-{self.sun_addon.id}"])[0]
        pay = record_payment(user=self.owner, customer=self.cust, amount=bill.balance, method="cash", bill=bill)
        self.sun_addon.refresh_from_db()
        self.assertEqual(self.sun_addon.valid_until, self.today + timedelta(days=93))
        cancel_payment(user=self.owner, payment=pay, reason="wrong customer")
        self.sun_addon.refresh_from_db()
        self.assertEqual(self.sun_addon.valid_until, self.today + timedelta(days=3))

    def test_agent_cannot_collect_for_another_collectors_customer(self):
        other_agent = make_user("pk2_agent2", Roles.AGENT, self.org)
        self.cust.collectors.set([other_agent])
        r = client_for(self.agent).post(f"/api/customers/{self.cust.id}/packs",
                                        {"packs": ["main"], "method": "cash"}, format="json")
        self.assertEqual(r.status_code, 404)
        self.assertFalse(Payment.objects.exists())

    def test_bad_input(self):
        c = client_for(self.agent)
        url = f"/api/customers/{self.cust.id}/packs"
        self.assertEqual(c.post(url, {"packs": "main", "method": "cash"}, format="json").status_code, 400)
        self.assertEqual(c.post(url, {"packs": ["main"], "method": "online"}, format="json").status_code, 400)
        self.assertEqual(c.post(url, {"packs": ["main"], "method": "cash", "latitude": "999"},
                                format="json").status_code, 400)
        self.assertEqual(client_for(self.owner).post(f"/api/customers/{self.cust.id}/addons", {"plan": "abc"},
                                                     format="json").status_code, 400)
        self.assertFalse(Payment.objects.exists())

    def test_customer_list_counts_packs_due(self):
        rows = {r["id"]: r for r in client_for(self.agent).get("/api/contacts").json()}
        self.assertEqual(rows[self.cust.id]["packs_due"], 1)          # Sun NXT (3 days); IPTV has 40 days

    def test_cable_customer_has_no_packs(self):
        cable_cust = make_customer(self.org, self.cable, mobile="9000000602", stb_number="STB602")
        self.assertEqual(client_for(self.agent).get(f"/api/customers/{cable_cust.id}/packs").json(), {"packs": []})


class AddonManageTests(PackSetup, TestCase):
    def setUp(self):
        self.make("PK3")

    def test_owner_adds_edits_removes(self):
        other = addon_plan(self.org, "Aha", "199", 30)
        c = client_for(self.owner)
        r = c.post(f"/api/customers/{self.cust.id}/addons", {"plan": other.id, "valid_until": ""}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(len(r.json()), 3)
        dup = c.post(f"/api/customers/{self.cust.id}/addons", {"plan": other.id}, format="json")
        self.assertEqual(dup.status_code, 400)
        not_addon = c.post(f"/api/customers/{self.cust.id}/addons", {"plan": self.net.id}, format="json")
        self.assertEqual(not_addon.status_code, 400)
        addon = CustomerAddon.objects.get(customer=self.cust, plan=other)
        d = (self.today + timedelta(days=20)).isoformat()
        r = c.patch(f"/api/customers/{self.cust.id}/addons/{addon.id}", {"valid_until": d}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        addon.refresh_from_db()
        self.assertEqual(addon.valid_until.isoformat(), d)
        self.assertEqual(c.delete(f"/api/customers/{self.cust.id}/addons/{addon.id}").status_code, 200)
        addon.refresh_from_db()
        self.assertFalse(addon.is_active)
        # can add it again after removing
        self.assertEqual(c.post(f"/api/customers/{self.cust.id}/addons", {"plan": other.id},
                                format="json").status_code, 201)

    def test_agent_cannot_manage_and_other_org_cannot_see(self):
        self.assertEqual(client_for(self.agent).post(f"/api/customers/{self.cust.id}/addons",
                                                     {"plan": self.sun.id}, format="json").status_code, 403)
        org2 = make_org("PK3B")
        owner2 = make_user("pk3b_owner", Roles.OWNER, org2)
        self.assertEqual(client_for(owner2).get(f"/api/customers/{self.cust.id}/addons").status_code, 404)
        # another operator's add-on plan can't be attached
        foreign = addon_plan(org2, "Zee5", "99", 30)
        self.assertEqual(client_for(self.owner).post(f"/api/customers/{self.cust.id}/addons",
                                                     {"plan": foreign.id}, format="json").status_code, 400)


@override_settings(**PARTNER)
class OnlineTogetherTests(PackSetup, TestCase):
    def setUp(self):
        self.make("PK4", online_pay_enabled=True, cashfree_merchant_id="MERCH-PK4")
        first, _ = online.create_batch(1)
        self.sticker = PaySticker.objects.get(number=first)
        online.link_sticker(user=self.agent, customer=self.cust, code=self.sticker.code)
        self.cf = FakeCashfree()
        p = mock.patch("billing.cashfree_partner.requests.request", self.cf)
        p.start()
        self.addCleanup(p.stop)
        self.web = APIClient()

    def test_sticker_shows_packs_and_pays_the_ticked_ones(self):
        info = self.web.get(f"/api/pay/{self.sticker.code}").json()
        self.assertEqual(info["state"], "due")
        keys = [p["key"] for p in info["packs"]]
        self.assertEqual(len(keys), 3)
        price = self.cust.monthly_amount()
        self.assertEqual(Decimal(info["amount"]), price + Decimal("299"))           # default ticks: main + Sun

        sun = f"addon-{self.sun_addon.id}"
        r = self.web.post(f"/api/pay/{self.sticker.code}/order", {"packs": ["main", sun]}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        oid = r.json()["order_id"]
        order = OnlineOrder.objects.get(order_id=oid)
        self.assertEqual(order.amount, price + Decimal("299"))
        self.cf.pay(oid)
        with self.captureOnCommitCallbacks(execute=True):
            done = self.web.get(f"/api/pay/{self.sticker.code}/orders/{oid}").json()
        self.assertEqual(done["status"], "paid")
        pays = Payment.objects.filter(group_ref=oid)
        self.assertEqual(pays.count(), 2)
        self.assertTrue(all(p.method == "online" for p in pays))
        self.sun_addon.refresh_from_db()
        self.assertEqual(self.sun_addon.valid_until, self.today + timedelta(days=93))

    def test_one_pack_paid_in_cash_meanwhile_refunds_whole_order(self):
        sun = f"addon-{self.sun_addon.id}"
        oid = self.web.post(f"/api/pay/{self.sticker.code}/order", {"packs": ["main", sun]},
                            format="json").json()["order_id"]
        bill = Bill.objects.get(addon=self.sun_addon)
        record_payment(user=self.agent, customer=self.cust, amount=bill.balance, method="cash", bill=bill)
        self.cf.pay(oid)
        with self.captureOnCommitCallbacks(execute=True):
            self.web.get(f"/api/pay/{self.sticker.code}/orders/{oid}")
        order = OnlineOrder.objects.get(order_id=oid)
        self.assertEqual(order.status, OnlineOrder.Status.REFUNDED)
        self.assertEqual(Decimal(str(self.cf.refunds[0][1]["refund_amount"])), order.amount)
        self.assertFalse(Payment.objects.filter(group_ref=oid).exists())
        self.cust.refresh_from_db()
        self.assertEqual(self.cust.valid_until, self.today + timedelta(days=5))    # main not extended

    def test_bad_pack_list(self):
        self.assertEqual(self.web.post(f"/api/pay/{self.sticker.code}/order",
                                       {"packs": [f"addon-{self.iptv_addon.id}"]}, format="json").status_code, 409)
        self.assertIn(self.web.post(f"/api/pay/{self.sticker.code}/order", {"packs": "main"},
                                    format="json").status_code, (400, 409))

    def test_personal_link_without_sticker(self):
        from notifications.customer_whatsapp import pay_link

        other = make_customer(self.org, self.net, mobile="9000000603", name="Murugan", stb_number="ONU603",
                              valid_until=self.today + timedelta(days=2))
        link = pay_link(other)
        other.refresh_from_db()
        self.assertTrue(other.pay_code and link.endswith(f"/p/{other.pay_code}"))
        self.assertEqual(len(other.pay_code), 12)                       # never the same as a 10-letter sticker code
        self.assertEqual(pay_link(other), link)                                    # stable
        info = self.web.get(f"/api/pay/{other.pay_code}").json()
        self.assertEqual(info["state"], "due")
        oid = self.web.post(f"/api/pay/{other.pay_code}/order", format="json").json()["order_id"]
        self.cf.pay(oid)
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.web.get(f"/api/pay/{other.pay_code}/orders/{oid}").json()["status"], "paid")
        # someone else's order can't be read through this link
        sticker_oid = self.web.post(f"/api/pay/{self.sticker.code}/order", format="json").json()["order_id"]
        self.assertEqual(self.web.get(f"/api/pay/{other.pay_code}/orders/{sticker_oid}").status_code, 404)
        self.assertEqual(self.web.get("/api/pay/NOPE1234").status_code, 404)

    def test_customer_app_picks_packs(self):
        r = APIClient().post("/api/customer/auth/login", {"mobile": "9000000601", "box_number": "ONU601"},
                             format="json")
        c = APIClient()
        c.credentials(HTTP_AUTHORIZATION=f"Bearer {r.json()['access']}")
        sun = f"addon-{self.sun_addon.id}"
        r = c.post("/api/customer/pay", {"packs": [sun]}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(OnlineOrder.objects.get(order_id=r.json()["order_id"]).amount, Decimal("299"))


@override_settings(WHATSAPP_BACKEND="console", PUBLIC_SITE_URL="https://lcodesk.in")
class CustomerWhatsAppTests(PackSetup, TestCase):
    def setUp(self):
        self.make("PK5", whatsapp_customers_enabled=True, customer_whatsapp_enabled=True, whatsapp_reminder_days=3)
        self.gateway = mock.Mock()
        self.gateway.send.return_value = mock.Mock(ok=True, provider_ref="ref", error="")

    def test_reminder_lists_only_expiring_packs_with_pay_link(self):
        self.assertEqual(queue_renew_reminders(self.today), 1)
        msg = SmsMessage.objects.get(customer=self.cust, channel="whatsapp")
        self.assertEqual(msg.kind, "due_reminder")
        name, names, amount, operator, link = msg.params
        self.assertIn("Sun NXT", names)
        self.assertNotIn("40 Mbps", names)                     # main ends in 5 days: outside 3-day window
        self.assertNotIn("IPTV", names)
        self.assertEqual(amount, "299")
        self.assertTrue(link.startswith("https://lcodesk.in/p/"))
        self.assertEqual(queue_renew_reminders(self.today), 0)  # not twice
        # sent through the outbox, using 1 credit (free SMS first) and never the SMS gateway
        result = process_outbox(gateway=self.gateway)
        self.assertEqual(result["sent"], 1)
        self.gateway.send.assert_not_called()
        msg.refresh_from_db()
        self.assertEqual(msg.status, SmsMessage.Status.SENT)
        self.assertTrue(msg.billed_as)

    @override_settings(SMS_INTERNET_ENABLED=True)
    def test_paid_receipt_whatsapp_instead_of_sms(self):
        self.org.internet_payment_sms_enabled = True
        self.org.save()
        bill = packs.bills_for(self.cust, ["main", f"addon-{self.sun_addon.id}"])
        pays = packs.pay_bills_together(user=self.agent, customer=self.cust, bills=bill, method="cash",
                                        group_ref=packs.new_group_ref())
        rows = SmsMessage.objects.filter(customer=self.cust)
        self.assertEqual(rows.count(), 1)
        msg = rows.get()
        self.assertEqual(msg.channel, "whatsapp")
        self.assertEqual(len(msg.params), 4)                          # name, amount, packs, operator: PDF attached
        self.assertEqual(msg.payment_id, pays[0].id)
        self.assertIn("Sun NXT (", msg.params[2])
        self.assertIn(f"{(self.today + timedelta(days=93)).day} ", msg.params[2])   # new end date shown

    @override_settings(SMS_INTERNET_ENABLED=True)
    def test_off_for_operator_means_plain_sms(self):
        self.org.internet_payment_sms_enabled = True
        self.org.whatsapp_customers_enabled = False
        self.org.save()
        self.assertEqual(queue_renew_reminders(self.today), 0)
        bill = packs.bills_for(self.cust, ["main"])[0]
        record_payment(user=self.agent, customer=self.cust, amount=bill.balance, method="cash", bill=bill)
        self.assertEqual(list(SmsMessage.objects.filter(customer=self.cust).values_list("channel", flat=True)),
                         ["sms"])

    def test_sms_switched_off_whatsapp_still_goes_but_sms_does_not(self):
        queue_renew_reminders(self.today)
        self.org.sms_enabled = False
        self.org.save()
        cable_cust = make_customer(self.org, self.cable, mobile="9000000605", stb_number="STB605",
                                   sms_opt_in=True)
        SmsMessage.objects.create(organization=self.org, kind="due_reminder", channel="sms", customer=cable_cust,
                                  to_mobile=cable_cust.mobile, body="x", dedupe_key="plain-sms")
        process_outbox(gateway=self.gateway)
        wa = SmsMessage.objects.get(customer=self.cust, channel="whatsapp")
        self.assertEqual(wa.status, SmsMessage.Status.SENT)           # WhatsApp keeps going
        sms = SmsMessage.objects.get(dedupe_key="plain-sms")
        self.assertEqual(sms.status, SmsMessage.Status.FAILED)        # SMS stays stopped
        self.gateway.send.assert_not_called()

    def _cable_bill(self, mobile="9000000606"):
        cust = make_customer(self.org, self.cable, mobile=mobile, stb_number=f"STB{mobile[-3:]}", name="Ravi")
        bill = Bill.objects.create(organization=self.org, customer=cust, period=self.today.replace(day=1),
                                   amount_due=Decimal("300"), due_date=self.today + timedelta(days=1))
        return cust, bill

    @override_settings(WHATSAPP_CABLE_DUE_TEMPLATE="lco_cable_due")
    def test_cable_reminder_on_whatsapp_when_sms_off(self):
        from notifications.services import queue_due_reminders

        self.org.sms_enabled = False
        self.org.save()
        cust, bill = self._cable_bill()
        self.assertEqual(queue_due_reminders(self.today), 1)
        msg = SmsMessage.objects.get(customer=cust)
        self.assertEqual((msg.channel, msg.kind, msg.template_id), ("whatsapp", "due_reminder", "lco_cable_due"))
        name, operator, month, amount, due, how = msg.params
        self.assertEqual((name, amount, month), ("Ravi", "300", f"{bill.period:%b %Y}"))
        self.assertTrue(how)                                          # online link or "pay our agent"
        self.assertEqual(queue_due_reminders(self.today), 0)          # not twice
        self.assertEqual(process_outbox(gateway=self.gateway)["sent"], 1)
        # if WhatsApp fails, no SMS fallback while SMS is off
        from notifications.services import sms_receipt_instead
        self.assertEqual(sms_receipt_instead(msg), [])

    @override_settings(WHATSAPP_CABLE_DUE_TEMPLATE="lco_cable_due")
    def test_cable_reminder_stays_sms_when_sms_on(self):
        from notifications.services import queue_due_reminders

        cust, _ = self._cable_bill("9000000607")
        queue_due_reminders(self.today)
        self.assertEqual(list(SmsMessage.objects.filter(customer=cust).values_list("channel", flat=True)), ["sms"])

    def test_cable_reminder_not_on_whatsapp_until_template_set(self):
        from notifications.services import queue_due_reminders

        self.org.sms_enabled = False
        self.org.save()
        cust, _ = self._cable_bill("9000000608")
        queue_due_reminders(self.today)
        self.assertFalse(SmsMessage.objects.filter(customer=cust, channel="whatsapp").exists())

    def test_cable_customer_gets_whatsapp_receipt_but_no_reminder(self):
        cable_cust = make_customer(self.org, self.cable, mobile="9000000604", stb_number="STB604")
        bill = Bill.objects.create(organization=self.org, customer=cable_cust, period=self.today.replace(day=1),
                                   amount_due=Decimal("230"), due_date=self.today)
        record_payment(user=self.agent, customer=cable_cust, amount=Decimal("230"), method="cash", bill=bill)
        self.assertEqual(list(SmsMessage.objects.filter(customer=cable_cust).values_list("channel", "kind")),
                         [("whatsapp", "payment_receipt")])                      # PDF receipt, not SMS
        queue_renew_reminders(self.today)
        self.assertFalse(SmsMessage.objects.filter(customer=cable_cust, kind="due_reminder").exists())


    def test_needs_superadmin_allow_and_operator_switch(self):
        self.org.customer_whatsapp_enabled = False                   # allowed, but operator has not switched it on
        self.org.save()
        self.assertEqual(queue_renew_reminders(self.today), 0)
        self.org.customer_whatsapp_enabled, self.org.whatsapp_customers_enabled = True, False   # not allowed
        self.org.save()
        self.assertEqual(queue_renew_reminders(self.today), 0)

    def test_reminder_day_chosen_by_operator(self):
        self.org.whatsapp_reminder_days = 2                           # Sun NXT ends in 3 days: not yet
        self.org.save()
        self.assertEqual(queue_renew_reminders(self.today), 0)
        self.assertEqual(queue_renew_reminders(self.today + timedelta(days=1)), 1)   # next day: 2 days left
        self.org.whatsapp_reminder_days = 4                           # main plan (5 days) still outside
        self.org.save()
        msg = SmsMessage.objects.get(customer=self.cust)
        self.assertNotIn("40 Mbps", msg.params[1])

    def test_customer_language_chosen_by_owner(self):
        r = client_for(self.owner).patch(f"/api/contacts/{self.cust.id}", {"whatsapp_language": "te"}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        queue_renew_reminders(self.today)
        msg = SmsMessage.objects.get(customer=self.cust)
        self.assertEqual(msg.language, "te")
        self.assertIn("ముగుస్తుంది", msg.params[1])                 # date words in Telugu too
        bad = client_for(self.owner).patch(f"/api/contacts/{self.cust.id}", {"whatsapp_language": "fr"}, format="json")
        self.assertEqual(bad.status_code, 400)
        self.assertEqual(client_for(self.agent).patch(f"/api/contacts/{self.cust.id}", {"whatsapp_language": "hi"},
                                                      format="json").status_code, 403)

    def test_owner_switches_on_only_their_part(self):
        c = client_for(self.owner)
        r = c.patch(f"/api/organizations/{self.org.id}", {"customer_whatsapp_enabled": False,
                                                          "whatsapp_reminder_days": 4}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.org.refresh_from_db()
        self.assertEqual((self.org.customer_whatsapp_enabled, self.org.whatsapp_reminder_days), (False, 4))
        self.assertEqual(c.patch(f"/api/organizations/{self.org.id}", {"whatsapp_reminder_days": 5},
                                 format="json").status_code, 400)                 # max 4 days
        self.assertEqual(c.patch(f"/api/organizations/{self.org.id}", {"whatsapp_reminder_days": 0},
                                 format="json").status_code, 400)
        c.patch(f"/api/organizations/{self.org.id}", {"whatsapp_customers_enabled": False}, format="json")
        self.org.refresh_from_db()
        self.assertTrue(self.org.whatsapp_customers_enabled)        # only the superadmin allows / stops it


class FollowUpTests(PackSetup, TestCase):
    def setUp(self):
        self.make("PK6", online_pay_enabled=True)

    def get(self, which, user=None):
        return client_for(user or self.owner).get(f"/api/follow-ups?list={which}")

    def test_expiring_and_expired(self):
        expired = make_customer(self.org, self.net, mobile="9000000605", name="Selvi", stb_number="ONU605",
                                valid_until=self.today - timedelta(days=4))
        r = self.get("expiring").json()
        self.assertEqual([row["name"] for row in r["results"]], ["Kavitha"])
        names = [i["name"] for i in r["results"][0]["items"]]
        self.assertEqual(names, ["Sun NXT", "RailWire 40 Mbps"])            # soonest first; IPTV (40d) not in
        self.assertTrue(r["results"][0]["pay_link"].endswith(f"/p/{Customer_pay_code(self.cust)}"))
        r = self.get("expired").json()
        self.assertEqual([row["id"] for row in r["results"]], [expired.id])

    def test_cable_unpaid_two_months(self):
        cust = make_customer(self.org, self.cable, mobile="9000000606", name="Raja", stb_number="STB606")
        m1 = (self.today.replace(day=1) - timedelta(days=1)).replace(day=1)
        for period in (m1, self.today.replace(day=1)):
            Bill.objects.create(organization=self.org, customer=cust, period=period, amount_due=Decimal("230"),
                                due_date=period + timedelta(days=10))
        one = make_customer(self.org, self.cable, mobile="9000000607", name="One", stb_number="STB607")
        Bill.objects.create(organization=self.org, customer=one, period=self.today.replace(day=1),
                            amount_due=Decimal("230"), due_date=self.today)
        r = self.get("unpaid").json()
        self.assertEqual([row["id"] for row in r["results"]], [cust.id])
        self.assertEqual(r["results"][0]["months"], 2)
        self.assertEqual(Decimal(r["results"][0]["total"]), Decimal("460"))

    def test_office_only(self):
        self.assertEqual(self.get("expiring", self.agent).status_code, 403)
        self.assertEqual(self.get("nonsense").status_code, 400)


def Customer_pay_code(customer):  # noqa: N802 - helper reads like a field
    customer.refresh_from_db()
    sticker = PaySticker.objects.filter(customer=customer, is_void=False).first()
    return sticker.code if sticker else customer.pay_code

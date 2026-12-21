"""Superadmin SMS on/off switch, and broadband early renewal online (billing/online.py quote/_start)."""
from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from billing import online
from billing.models import Bill, PaySticker
from core.permissions import Roles
from notifications.models import SmsMessage
from notifications.services import enqueue_customer_sms, process_outbox
from orgs.billing import SMS_STOPPED_ERROR

from .helpers import client_for, make_customer, make_org, make_plans, make_user
from .test_online_pay import PARTNER, FakeCashfree


class SmsSwitchTests(TestCase):
    def setUp(self):
        self.org = make_org("SMS1", sms_credits=10)
        self.other = make_org("SMS2", sms_credits=10)
        cable, _ = make_plans(self.org)
        cable2, _ = make_plans(self.other)
        self.c1 = make_customer(self.org, cable, mobile="9000000401")
        self.c2 = make_customer(self.other, cable2, mobile="9000000402")
        self.gateway = mock.Mock()
        self.gateway.send.return_value = mock.Mock(ok=True, provider_ref="ref", error="")

    def queue(self, customer, key):
        enqueue_customer_sms(customer=customer, kind="payment", body=lambda lang: "hello", dedupe_key=key)

    def test_switched_off_operator_sends_nothing_and_pays_nothing(self):
        self.org.sms_enabled = False
        self.org.save()
        self.queue(self.c1, "a")
        self.queue(self.c2, "b")
        result = process_outbox(gateway=self.gateway)
        self.assertEqual(result, {"sent": 1, "failed": 1})
        self.assertEqual(self.gateway.send.call_count, 1)             # only the other operator's SMS went out
        stopped = SmsMessage.objects.get(organization=self.org)
        self.assertEqual(stopped.status, SmsMessage.Status.FAILED)
        self.assertEqual(stopped.last_error, SMS_STOPPED_ERROR)
        self.org.refresh_from_db()
        self.assertEqual(self.org.sms_credits, 10)                    # nothing charged
        self.assertEqual(SmsMessage.objects.get(organization=self.other).status, SmsMessage.Status.SENT)

    def test_owner_cannot_switch_it_back_on(self):
        self.org.sms_enabled = False
        self.org.save()
        owner = make_user("sms_owner", Roles.OWNER, self.org)
        client_for(owner).patch(f"/api/organizations/{self.org.id}", {"sms_enabled": True}, format="json")
        self.org.refresh_from_db()
        self.assertFalse(self.org.sms_enabled)

    def test_superadmin_can(self):
        admin = make_user("sms_admin", Roles.PLATFORM_ADMIN)
        r = client_for(admin).patch(f"/api/organizations/{self.org.id}", {"sms_enabled": False}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.org.refresh_from_db()
        self.assertFalse(self.org.sms_enabled)


@override_settings(**PARTNER)
class BroadbandRenewTests(TestCase):
    def setUp(self):
        cache.clear()
        self.today = timezone.localdate()
        self.org = make_org("BBR", online_pay_enabled=True, cashfree_merchant_id="MERCH-BBR",
                            require_checkin_for_collection=False, require_gps_for_collection=False)
        _, self.net = make_plans(self.org)
        self.agent = make_user("bbr_agent", Roles.AGENT, self.org)
        self.cust = make_customer(self.org, self.net, mobile="9000000501", stb_number="ONU501",
                                  valid_until=self.today + timedelta(days=10))
        first, _ = online.create_batch(1)
        self.sticker = PaySticker.objects.get(number=first)
        online.link_sticker(user=self.agent, customer=self.cust, code=self.sticker.code)
        self.cf = FakeCashfree()
        p = mock.patch("billing.cashfree_partner.requests.request", self.cf)
        p.start()
        self.addCleanup(p.stop)

    def info(self):
        return APIClient().get(f"/api/pay/{self.sticker.code}").json()

    def test_renew_early_from_the_sticker(self):
        self.assertFalse(Bill.objects.filter(customer=self.cust).exists())   # nothing due yet: 10 days left
        info = self.info()
        price = self.cust.monthly_amount()
        self.assertEqual(info["state"], "due")
        self.assertEqual(Decimal(info["amount"]), price)
        self.assertEqual(info["valid_until"], (self.today + timedelta(days=10)).isoformat())
        renews_to = self.today + timedelta(days=10 + self.cust.validity_days())
        self.assertEqual(info["renews_to"], renews_to.isoformat())
        self.assertFalse(Bill.objects.filter(customer=self.cust).exists())   # looking made no bill

        r = APIClient().post(f"/api/pay/{self.sticker.code}/order", format="json")
        self.assertEqual(r.status_code, 201, r.content)
        bill = Bill.objects.get(customer=self.cust)
        self.assertEqual(bill.period, self.today + timedelta(days=10))       # starts at the old expiry
        oid = r.json()["order_id"]
        self.cf.pay(oid)
        done = APIClient().get(f"/api/pay/{self.sticker.code}/orders/{oid}").json()
        self.assertEqual(done["status"], "paid")
        self.cust.refresh_from_db()
        self.assertEqual(self.cust.valid_until, renews_to)                    # no days lost
        self.assertEqual(self.info()["state"], "nothing_due")                # can't pay again right away

    def test_not_months_ahead(self):
        self.cust.valid_until = self.today + timedelta(days=online.EARLY_RENEW_DAYS + 1)
        self.cust.save()
        self.assertEqual(self.info()["state"], "nothing_due")
        self.assertEqual(APIClient().post(f"/api/pay/{self.sticker.code}/order").status_code, 409)
        self.cust.valid_until = self.today + timedelta(days=online.EARLY_RENEW_DAYS)
        self.cust.save()
        self.assertEqual(self.info()["state"], "due")

    def test_expired_renews_from_today(self):
        self.cust.valid_until = self.today - timedelta(days=5)
        self.cust.save()
        info = self.info()
        self.assertEqual(info["renews_to"], (self.today + timedelta(days=self.cust.validity_days())).isoformat())

    def test_customer_app_shows_renewal(self):
        r = APIClient().post("/api/customer/auth/login", {"mobile": "9000000501", "box_number": "ONU501"},
                             format="json")
        self.assertEqual(r.status_code, 200, r.content)
        c = APIClient()
        c.credentials(HTTP_AUTHORIZATION=f"Bearer {r.json()['access']}")
        info = c.get("/api/customer/pay").json()
        self.assertEqual(info["state"], "due")
        self.assertIn("renews_to", info)
        self.assertEqual(c.post("/api/customer/pay").status_code, 201)

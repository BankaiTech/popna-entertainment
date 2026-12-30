"""seed_demo: a demo broadband operator that is safe on the live server; broadband dashboard numbers."""
from datetime import timedelta
from io import StringIO

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase
from django.utils import timezone

from billing import packs
from core.permissions import Roles
from customers.models import Customer
from notifications.models import SmsMessage
from orgs.models import Organization

from .helpers import client_for, make_customer, make_org, make_plans, make_user


class SeedDemoTests(TestCase):
    def seed(self, **kw):
        out = StringIO()
        call_command("seed_demo", code=kw.pop("code", "DEMOT"), customers=kw.pop("customers", 12), stdout=out, **kw)
        return out.getvalue()

    def test_creates_a_working_demo_and_sends_nothing(self):
        out = self.seed()
        org = Organization.objects.get(code="DEMOT")
        self.assertEqual(Customer.objects.filter(organization=org).count(), 12)
        self.assertFalse(org.online_pay_enabled)
        self.assertFalse(org.customer_whatsapp_enabled)
        self.assertFalse(org.whatsapp_summary_enabled)
        self.assertFalse(SmsMessage.objects.filter(organization=org).exists())
        self.assertIn("demot_owner", out)
        owner = org.users.get(username="demot_owner")
        self.assertTrue(owner.check_password(out.split("demot_owner")[1].split()[0]))   # printed password works
        month = client_for(owner).get("/api/dashboard/stats").json()["this_month"]
        self.assertGreater(float(month["collected"]), 0)

    def test_refuses_real_operators_and_needs_reset(self):
        make_org("DEMOX")
        with self.assertRaises(CommandError):
            self.seed(code="DEMOX")
        make_org("REAL1")
        with self.assertRaises(CommandError):
            self.seed(code="REAL1", reset=True)
        self.seed()
        with self.assertRaises(CommandError):
            self.seed()                                   # exists: needs --reset
        out = self.seed(reset=True)                       # fresh again, new passwords
        self.assertEqual(Customer.objects.filter(organization__code="DEMOT").count(), 12)
        self.assertIn("Demo operator ready", out)

    def test_gst_prices_are_round(self):
        self.seed(gstin="09ABCDE1234F1Z5")
        from customers.models import Plan

        finals = sorted(str(p.final_price) for p in Plan.objects.filter(organization__code="DEMOT", is_addon=False))
        self.assertEqual(finals, ["1899.00", "499.00", "699.00", "999.00"])


class BroadbandDashboardTests(TestCase):
    def test_this_month_counts_broadband_renewals(self):
        org = make_org("BBD", require_gps_for_collection=False, require_checkin_for_collection=False)
        _, net = make_plans(org)
        owner = make_user("bbd_owner", Roles.OWNER, org)
        today = timezone.localdate()
        # Plan ends today, so the renewal starts today: inside this month on any date (a plan ending in 2 days made
        # the test fail in the last 2 days of every month, when the renewal belongs to next month).
        c = make_customer(org, net, mobile="9000000801", stb_number="ONU801", valid_until=today)
        packs.collect(user=owner, customer=c, keys=["main"], method="cash")
        r = client_for(owner).get("/api/dashboard/stats")
        self.assertEqual(r.status_code, 200, r.content[:200])
        month = r.json()["this_month"]
        self.assertGreater(float(month["collected"]), 0)
        self.assertGreater(float(month["billed"]), 0)

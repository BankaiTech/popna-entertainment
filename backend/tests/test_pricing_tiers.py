"""Price by active customers, SMS included by plan, old prices kept for existing operators."""
from datetime import timedelta
from decimal import Decimal

from django.core.cache import cache
from django.test import TestCase
from django.utils import timezone

from core.permissions import Roles
from customers.models import Customer
from orgs import billing
from orgs.pricing import effective_free_sms, plan_for

from .helpers import client_for, make_customer, make_org, make_plans, make_user


class PlanForTests(TestCase):
    def test_tiers(self):
        self.assertEqual((plan_for(0)["prices"][1], plan_for(0)["sms"]), (Decimal("499"), 500))
        self.assertEqual(plan_for(500)["prices"][1], Decimal("499"))
        self.assertEqual((plan_for(501)["prices"][1], plan_for(501)["sms"]), (Decimal("799"), 1500))
        self.assertEqual(plan_for(1500)["prices"][6], Decimal("4299"))
        self.assertEqual((plan_for(1501)["prices"][12], plan_for(1501)["sms"]), (Decimal("12999"), 3000))
        big = plan_for(3250)  # 3 extra hundreds -> 1299 + 120
        self.assertEqual((big["prices"][1], big["prices"][12], big["sms"], big["custom"]),
                         (Decimal("1419"), Decimal("14190"), 3250, True))


class RenewalPriceTests(TestCase):
    def setUp(self):
        cache.clear()
        self.org = make_org("PT1")
        self.owner = make_user("pt_owner", Roles.OWNER, org=self.org)
        self.cable, _ = make_plans(self.org)

    def add(self, n, active=True):
        for i in range(n):
            c = make_customer(self.org, self.cable, mobile=f"9{len(str(i))}{i:08d}"[:10], stb_number=f"PT-{i}-{active}")
            if not active:
                Customer.objects.filter(pk=c.pk).update(status=Customer.Status.INACTIVE)

    def test_price_follows_active_customers(self):
        self.add(3)
        self.add(2, active=False)  # inactive ones are not counted
        self.assertEqual(billing.renewal_price(self.org, 1), Decimal("499.00"))
        self.assertEqual(billing.renewal_price(self.org, 12), Decimal("4999.00"))
        self.assertIsNone(billing.renewal_price(self.org, 5))
        self.assertEqual(effective_free_sms(self.org), 500)

    def test_special_fee_wins(self):
        self.org.monthly_fee = Decimal("250")
        self.org.save()
        self.assertEqual(billing.renewal_price(self.org, 6), Decimal("1500.00"))
        self.assertEqual(effective_free_sms(self.org), 70)

    def test_old_price_until_date(self):
        today = timezone.localdate()
        self.org.legacy_price_until = today + timedelta(days=30)
        self.org.save()
        self.assertEqual(billing.renewal_price(self.org, 1), Decimal("375.00"))
        self.assertEqual(billing.renewal_price(self.org, 12), Decimal("4050.00"))
        self.assertEqual(effective_free_sms(self.org), 70)
        self.org.legacy_price_until = today - timedelta(days=1)
        self.org.save()
        self.assertEqual(billing.renewal_price(self.org, 1), Decimal("499.00"))

    def test_my_plan_and_checkout_use_new_price(self):
        self.add(2)
        c = client_for(self.owner)
        plan = c.get("/api/my-plan").json()
        self.assertEqual(plan["subscription"]["plan"]["basis"], "customers")
        self.assertEqual(plan["subscription"]["plan"]["active_customers"], 2)
        self.assertEqual(plan["sms"]["free_limit"], 500)
        amounts = {o["months"]: o["amount"] for o in plan["subscription"]["renewal_options"]}
        self.assertEqual(amounts, {1: "499.00", 3: "1449.00", 6: "2699.00", 12: "4999.00"})
        # "I paid" records the server price, never one from the browser
        r = c.post("/api/platform-payments", {"kind": "renewal", "quantity": 6, "amount": "1", "utr": "123456789012"},
                   format="json")
        self.assertIn(r.status_code, (200, 201), r.content)
        self.assertEqual(r.json()["amount"], "2699.00")

    def test_included_sms_are_free_when_sending(self):
        cache.clear()
        self.add(1)
        self.assertEqual(billing.reserve_sms(self.org.id), "free")
        self.org.sms_free_per_month = 0
        self.org.legacy_price_until = timezone.localdate() + timedelta(days=5)
        self.org.save()
        cache.clear()
        self.assertIsNone(billing.reserve_sms(self.org.id))  # legacy: own setting (0), no credits


class NewOperatorDefaultsTests(TestCase):
    def test_new_operators_pay_35_paise_per_extra_sms(self):
        self.assertEqual(make_org("PT2").sms_rate, Decimal("0.35"))


class AdminSetsOldPriceTests(TestCase):
    def test_only_platform_admin_sets_old_price_date(self):
        cache.clear()
        org = make_org("PT3")
        owner = make_user("pt3_owner", Roles.OWNER, org=org)
        admin = make_user("pt3_platform", Roles.PLATFORM_ADMIN)
        until = (timezone.localdate() + timedelta(days=60)).isoformat()
        client_for(owner).patch(f"/api/organizations/{org.id}", {"legacy_price_until": until}, format="json")
        org.refresh_from_db()
        self.assertIsNone(org.legacy_price_until)  # owner cannot keep the old price
        r = client_for(admin).patch(f"/api/organizations/{org.id}", {"legacy_price_until": until}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual((r.json()["legacy_price_until"], r.json()["sms_free_limit"]), (until, 70))
        org.refresh_from_db()
        self.assertEqual(billing.renewal_price(org, 1), Decimal("375.00"))
        r = client_for(admin).patch(f"/api/organizations/{org.id}", {"legacy_price_until": None}, format="json")
        self.assertEqual(r.json()["sms_free_limit"], 500)

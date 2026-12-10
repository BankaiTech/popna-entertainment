"""Price by customers, SMS included by the plan paid for, same rules for every operator."""
from datetime import date, timedelta
from decimal import Decimal

from django.core.cache import cache
from django.test import TestCase
from django.utils import timezone

from billing.models import Bill, Payment
from core.permissions import Roles
from customers.models import Customer
from orgs import billing
from orgs.models import PlatformPayment
from orgs.pricing import counted_customers, effective_free_sms, plan_for

from .helpers import client_for, make_customer, make_org, make_plans, make_user


class PlanForTests(TestCase):
    def test_tiers(self):
        self.assertEqual((plan_for(0)["prices"][1], plan_for(0)["sms"]), (Decimal("499"), 500))
        self.assertEqual(plan_for(500)["prices"][1], Decimal("499"))
        self.assertEqual((plan_for(501)["prices"][1], plan_for(501)["sms"]), (Decimal("799"), 1500))
        self.assertEqual(plan_for(1500)["prices"][6], Decimal("4299"))
        self.assertEqual((plan_for(1501)["prices"][12], plan_for(1501)["sms"]), (Decimal("12990"), 3000))
        big = plan_for(3250)  # 3 extra hundreds -> 1299 + 120, covers 3,300
        self.assertEqual((big["prices"][1], big["prices"][12], big["sms"], big["custom"], big["covers"]),
                         (Decimal("1419"), Decimal("14190"), 3300, True, 3300))


class PricingBase(TestCase):
    def setUp(self):
        cache.clear()
        self.org = make_org("PT1")
        self.owner = make_user("pt_owner", Roles.OWNER, org=self.org)
        self.agent = make_user("pt_agent", Roles.AGENT, org=self.org)
        self.platform = make_user("pt_platform", Roles.PLATFORM_ADMIN)
        self.cable, _ = make_plans(self.org)
        self.n = 0

    def add(self, n, active=True):
        made = []
        for _ in range(n):
            self.n += 1
            c = make_customer(self.org, self.cable, mobile=f"9{self.n:09d}", stb_number=f"PT-{self.n}")
            if not active:
                Customer.objects.filter(pk=c.pk).update(status=Customer.Status.INACTIVE)
            made.append(c)
        return made

    def pay(self, customer, days_ago=0, status=Payment.Status.VALID):
        bill = Bill.objects.create(organization=self.org, customer=customer, period=date(2026, 1, 1),
                                   amount_due=Decimal("200"), due_date=date(2026, 1, 20))
        Payment.objects.create(organization=self.org, bill=bill, customer=customer, amount=Decimal("200"),
                               collected_by=self.agent, receipt_no=f"R{customer.pk}-{days_ago}", status=status,
                               collected_at=timezone.now() - timedelta(days=days_ago))


class RenewalPriceTests(PricingBase):
    def test_price_follows_customers(self):
        self.add(3)
        self.add(2, active=False)  # inactive with no recent payment: not counted
        self.assertEqual(counted_customers(self.org), 3)
        self.assertEqual(billing.renewal_quote(self.org, 1), (Decimal("499.00"), 500))
        self.assertEqual(billing.renewal_price(self.org, 12), Decimal("4990.00"))
        self.assertEqual(billing.renewal_quote(self.org, 5), (None, None))

    def test_switching_customers_off_before_renewal_does_not_lower_count(self):
        paid_recently, paid_long_ago, cancelled = self.add(3, active=False)
        self.pay(paid_recently, days_ago=10)
        self.pay(paid_long_ago, days_ago=60)
        self.pay(cancelled, days_ago=5, status=Payment.Status.CANCELLED)
        self.add(1)
        self.assertEqual(counted_customers(self.org), 2)  # the active one + the one that paid 10 days ago

    def test_special_fee_wins(self):
        self.org.monthly_fee = Decimal("250")
        self.org.plan_customers = 1500
        self.org.save()
        self.assertEqual(billing.renewal_quote(self.org, 6), (Decimal("1500.00"), None))
        self.assertEqual(effective_free_sms(self.org), 70)


class IncludedSmsTests(PricingBase):
    def test_existing_operator_keeps_own_free_sms_until_paying_new_price(self):
        self.add(2)
        self.assertIsNone(self.org.plan_customers)
        self.assertEqual(effective_free_sms(self.org), 70)
        self.assertEqual(billing.reserve_sms(self.org.id), "free")

    def test_paid_plan_sets_included_sms_not_todays_count(self):
        self.org.plan_customers = 500
        self.org.save()
        self.assertEqual(effective_free_sms(self.org), 500)
        self.org.plan_customers = 3300
        self.org.save()
        self.assertEqual(effective_free_sms(self.org), 3300)

    def test_cache_cleared_when_plan_changes(self):
        self.org.sms_free_per_month = 0
        self.org.save()
        self.assertIsNone(billing.reserve_sms(self.org.id))  # nothing free, no credits
        self.org.plan_customers = 500
        self.org.save()
        self.assertEqual(billing.reserve_sms(self.org.id), "free")


class CheckoutFlowTests(PricingBase):
    def test_claim_records_plan_and_approval_applies_it(self):
        self.add(2)
        c = client_for(self.owner)
        plan = c.get("/api/my-plan").json()
        summary = plan["subscription"]["plan"]
        self.assertEqual((summary["basis"], summary["active_customers"], summary["plan_customers"]),
                         ("customers", 2, None))
        self.assertEqual((summary["next_monthly"], summary["next_sms"], summary["sms_included"]), ("499", 500, 70))
        amounts = {o["months"]: o["amount"] for o in plan["subscription"]["renewal_options"]}
        self.assertEqual(amounts, {1: "499.00", 3: "1449.00", 6: "2699.00", 12: "4990.00"})
        # "I paid": amount and plan from the server, never from the browser
        r = c.post("/api/platform-payments", {"kind": "renewal", "quantity": 6, "amount": "1",
                                              "utr": "123456789012"}, format="json")
        self.assertIn(r.status_code, (200, 201), r.content)
        self.assertEqual(r.json()["amount"], "2699.00")
        payment = PlatformPayment.objects.get(pk=r.json()["id"])
        self.assertEqual(payment.plan_customers, 500)
        # customers grow before the app owner approves: the priced plan is applied, not today's count
        self.add(600)
        client_for(self.platform).post(f"/api/platform-payments/{payment.id}/approve")
        self.org.refresh_from_db()
        self.assertEqual(self.org.plan_customers, 500)
        self.assertEqual(client_for(self.owner).get("/api/my-plan").json()["sms"]["free_limit"], 500)
        summary = client_for(self.owner).get("/api/my-plan").json()["subscription"]["plan"]
        self.assertEqual((summary["over_plan"], summary["next_monthly"], summary["next_plan_customers"]),
                         (True, "799", 1500))

    def test_sms_pack_has_no_plan(self):
        r = client_for(self.owner).post("/api/platform-payments", {"kind": "sms", "quantity": 100,
                                                                   "utr": "123456789012"}, format="json")
        self.assertIsNone(PlatformPayment.objects.get(pk=r.json()["id"]).plan_customers)

    def test_admin_renew_sets_plan_for_todays_customers(self):
        self.add(3)
        r = client_for(self.platform).patch(f"/api/organizations/{self.org.id}", {"renew_months": 1}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual((r.json()["plan_customers"], r.json()["sms_free_limit"]), (500, 500))
        # the admin form sends the current plan back unchanged: still recomputed on renew
        self.add(600)
        r = client_for(self.platform).patch(f"/api/organizations/{self.org.id}",
                                            {"renew_months": 1, "plan_customers": 500}, format="json")
        self.assertEqual(r.json()["plan_customers"], 1500)
        # a plan typed by hand wins
        r = client_for(self.platform).patch(f"/api/organizations/{self.org.id}",
                                            {"renew_months": 1, "plan_customers": 3000}, format="json")
        self.assertEqual(r.json()["plan_customers"], 3000)

    def test_only_platform_admin_sets_plan(self):
        client_for(self.owner).patch(f"/api/organizations/{self.org.id}", {"plan_customers": 3000}, format="json")
        self.org.refresh_from_db()
        self.assertIsNone(self.org.plan_customers)


class NewOperatorDefaultsTests(TestCase):
    def test_extra_sms_rate(self):
        self.assertEqual(make_org("PT2").sms_rate, Decimal("0.35"))


class PublicPricingTests(TestCase):
    def test_public_price_list(self):
        from rest_framework.test import APIClient

        c = APIClient()
        c.credentials(HTTP_AUTHORIZATION="Bearer junk")  # a stale token must not break the public page
        r = c.get("/api/pricing")
        self.assertEqual(r.status_code, 200, r.content)
        d = r.json()
        self.assertEqual([t["customers"] for t in d["tiers"]], [500, 1500, 3000])
        self.assertEqual(d["tiers"][1]["prices"], {"1": "799", "3": "2319", "6": "4299", "12": "7990"})
        self.assertEqual((d["per_100_above_top"], d["extra_sms_rate"]), ("40", "0.35"))
        self.assertEqual(set(d), {"tiers", "per_100_above_top", "month_multipliers", "extra_sms_rate",
                                  "counted_note_days"})
        self.assertEqual(c.post("/api/pricing").status_code, 405)


class PlanChoiceTests(PricingBase):
    def test_choices_and_bigger_plan(self):
        self.add(600)  # needs Growth (1,500)
        plan = client_for(self.owner).get("/api/my-plan").json()["subscription"]["plan"]
        ch = {c["plan_customers"]: c for c in plan["choices"]}
        self.assertEqual(list(ch), [500, 1500, 3000])
        self.assertEqual((ch[500]["allowed"], ch[1500]["allowed"], ch[3000]["allowed"]), (False, True, True))
        self.assertEqual({o["months"]: o["amount"] for o in ch[3000]["options"]}[12], "12990.00")
        self.assertEqual({o["months"]: o["save"] for o in ch[1500]["options"]}[12], "1598.00")  # 12 x 799 - 7990
        c = client_for(self.owner)
        # bigger plan: Pro for 12 months
        r = c.post("/api/platform-payments", {"kind": "renewal", "quantity": 12, "plan_customers": 3000,
                                              "utr": "PRO123456"}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(r.json()["amount"], "12990.00")
        self.assertEqual(PlatformPayment.objects.get(pk=r.json()["id"]).plan_customers, 3000)
        # smaller than needed, or not a listed plan: refused
        for bad in (500, 1000, 1499, 2000, 99999):
            r = c.post("/api/platform-payments", {"kind": "renewal", "quantity": 1, "plan_customers": bad},
                       format="json")
            self.assertEqual(r.status_code, 400, (bad, r.content))
            self.assertIn("plan_customers", r.json())
        for bad in (0, -5, "abc"):
            r = c.post("/api/platform-payments", {"kind": "renewal", "quantity": 1, "plan_customers": bad},
                       format="json")
            self.assertEqual(r.status_code, 400, bad)

    def test_above_top_only_own_plan(self):
        from orgs.billing import renewal_quote
        self.assertEqual(renewal_quote(self.org, 1, count=3250, plan_customers=3300), (Decimal("1419.00"), 3300))
        for bad in (3000, 1500, 3400, 5000):
            with self.assertRaises(billing.PlanNotAllowed):
                renewal_quote(self.org, 1, count=3250, plan_customers=bad)

    def test_special_fee_has_no_choices(self):
        self.org.monthly_fee = Decimal("300")
        self.org.save()
        plan = client_for(self.owner).get("/api/my-plan").json()["subscription"]["plan"]
        self.assertEqual(plan["choices"], [])
        r = client_for(self.owner).post("/api/platform-payments", {"kind": "renewal", "quantity": 1,
                                                                   "plan_customers": 3000}, format="json")
        self.assertEqual(r.json()["amount"], "300.00")  # special fee wins; plan choice ignored

    def test_checkout_passes_plan(self):
        from unittest import mock
        self.add(2)
        with mock.patch("orgs.cashfree.enabled", return_value=True), \
                mock.patch("orgs.cashfree.create_order", return_value={"payment_session_id": "s"}):
            r = client_for(self.owner).post("/api/platform-payments/checkout", {
                "kind": "renewal", "quantity": 12, "plan_customers": 1500, "gateway": "cashfree"}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(r.json()["amount"], "7990.00")
        self.assertEqual(PlatformPayment.objects.get(gateway_order_id=r.json()["order_id"]).plan_customers, 1500)
        with mock.patch("orgs.cashfree.enabled", return_value=True):
            r = client_for(self.owner).post("/api/platform-payments/checkout", {
                "kind": "renewal", "quantity": 12, "plan_customers": 1000, "gateway": "cashfree"}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertFalse(PlatformPayment.objects.filter(plan_customers=1000).exists())

    def test_agent_cannot_pay(self):
        r = client_for(self.agent).post("/api/platform-payments", {"kind": "renewal", "quantity": 1,
                                                                   "plan_customers": 500}, format="json")
        self.assertEqual(r.status_code, 403)

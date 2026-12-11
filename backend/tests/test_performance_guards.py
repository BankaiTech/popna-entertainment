"""Speed guards: a remote database makes every extra query cost ~20-60 ms, so lists must not grow per row."""
from datetime import timedelta
from decimal import Decimal

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from billing import views as billing_views
from billing.models import Payment
from billing.services import current_bill
from core.permissions import Roles

from .helpers import client_for, make_customer, make_org, make_plans, make_user


class CustomerListQueryTests(TestCase):
    def setUp(self):
        self.org = make_org("PERF")
        self.cable, self.net = make_plans(self.org)
        self.owner = make_user("perf_owner", Roles.OWNER, self.org)
        self.agent = make_user("perf_agent", Roles.AGENT, self.org)

    def add(self, n, start):
        today = timezone.localdate()
        for i in range(start, start + n):
            plan = self.net if i % 2 else self.cable
            c = make_customer(self.org, plan, mobile=f"98{i:08d}", name=f"C{i}",
                              valid_until=today + timedelta(days=3) if plan == self.net else None)
            c.collectors.add(self.agent)
            current_bill(c)

    def count(self, user):
        c = client_for(user)
        with CaptureQueriesContext(connection) as q:
            r = c.get("/api/contacts")
        self.assertEqual(r.status_code, 200)
        return len(q.captured_queries), len(r.json())

    def test_query_count_does_not_grow_with_customers(self):
        self.add(4, 0)
        small = {u.username: self.count(u) for u in (self.owner, self.agent)}
        self.add(20, 100)  # internet customers read the operator's reminder setting: must not be a query each
        big = {u.username: self.count(u) for u in (self.owner, self.agent)}
        for who in small:
            self.assertEqual(big[who][1], small[who][1] + 20)
            self.assertEqual(big[who][0], small[who][0], f"{who}: queries grew with customers {small[who]} -> {big[who]}")


class CappedListTests(TestCase):
    def test_unfiltered_payment_list_is_capped_newest_first(self):
        org = make_org("CAP")
        cable, _ = make_plans(org)
        owner = make_user("cap_owner", Roles.OWNER, org)
        cust = make_customer(org, cable)
        bill = current_bill(cust)
        now = timezone.now()
        for i in range(5):
            Payment.objects.create(organization=org, bill=bill, customer=cust, amount=Decimal("1"), collected_by=owner,
                                   collected_at=now - timedelta(minutes=i), receipt_no=f"R{i}")
        old = billing_views.PaymentViewSet.max_list_rows
        billing_views.PaymentViewSet.max_list_rows = 3
        try:
            r = client_for(owner).get("/api/payments")
            self.assertEqual([p["receipt_no"] for p in r.json()], ["R0", "R1", "R2"])
            self.assertEqual(r["X-Result-Limit"], "3")
            # A filtered list under the cap has no limit header.
            r = client_for(owner).get("/api/payments", {"customer": cust.id, "method": "upi"})
            self.assertEqual((r.json(), r.has_header("X-Result-Limit")), ([], False))
        finally:
            billing_views.PaymentViewSet.max_list_rows = old

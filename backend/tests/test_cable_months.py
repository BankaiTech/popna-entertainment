"""Cable: last month + this month collected together (billing/months.py)."""
from datetime import timedelta
from decimal import Decimal

from django.core.cache import cache
from django.test import TestCase
from django.utils import timezone

from billing.models import Bill, Payment
from billing.services import get_or_create_bill, month_start
from core.models import AuditLog
from core.permissions import Roles
from notifications.models import SmsMessage

from .helpers import client_for, make_customer, make_org, make_plans, make_user


class CableMonthsTests(TestCase):
    def setUp(self):
        cache.clear()
        self.today = timezone.localdate()
        self.this = month_start(self.today)
        self.last = month_start(self.this - timedelta(days=1))
        self.before = month_start(self.last - timedelta(days=1))
        self.org = make_org("CM1", sms_credits=20, require_checkin_for_collection=False, require_gps_for_collection=False)
        self.cable, self.net = make_plans(self.org)  # cable Rs 230
        self.agent = make_user("cm1_agent", Roles.AGENT, self.org)
        self.cust = make_customer(self.org, self.cable, mobile="9000000701", name="Selvi", stb_number="STB701")
        self.old_bill = get_or_create_bill(self.cust, self.last)
        self.api = client_for(self.agent)

    def url(self, c=None):
        return f"/api/customers/{(c or self.cust).id}/months"

    def test_lists_unpaid_months_oldest_first_with_this_month(self):
        months = self.api.get(self.url()).json()["months"]
        self.assertEqual([m["period"] for m in months], [self.last.isoformat(), self.this.isoformat()])
        self.assertEqual([m["current"] for m in months], [False, True])
        self.assertEqual(months[0]["balance"], "230.00")

    def test_paid_month_not_listed(self):
        paid = get_or_create_bill(self.cust, self.before)
        Bill.objects.filter(pk=paid.pk).update(status=Bill.Status.PAID, amount_paid=paid.amount_due)
        periods = [m["period"] for m in self.api.get(self.url()).json()["months"]]
        self.assertNotIn(self.before.isoformat(), periods)

    def test_collect_both_months_one_group_one_message(self):
        months = self.api.get(self.url()).json()["months"]
        r = self.api.post(self.url(), {"bill_ids": [m["bill_id"] for m in months], "amount": "460", "method": "cash"},
                          format="json")
        self.assertEqual(r.status_code, 201, r.content)
        body = r.json()
        self.assertEqual(Decimal(body["total"]), Decimal("460"))
        self.assertEqual(len(body["payments"]), 2)
        pays = Payment.objects.filter(customer=self.cust).order_by("bill__period")
        self.assertEqual([p.bill.period for p in pays], [self.last, self.this])
        self.assertEqual(len({p.group_ref for p in pays}), 1)
        self.assertTrue(pays[0].group_ref)
        self.assertEqual(set(Bill.objects.filter(customer=self.cust).values_list("status", flat=True)), {"paid"})
        self.assertEqual(SmsMessage.objects.filter(customer=self.cust, kind="payment_receipt").count(), 1)
        self.assertEqual(self.api.get(self.url()).json()["months"], [])

    def test_short_payment_clears_oldest_month_first(self):
        months = self.api.get(self.url()).json()["months"]
        r = self.api.post(self.url(), {"bill_ids": [m["bill_id"] for m in months][::-1], "amount": "300", "method": "upi"},
                          format="json")
        self.assertEqual(r.status_code, 201, r.content)
        self.old_bill.refresh_from_db()
        now_bill = Bill.objects.get(customer=self.cust, period=self.this, addon=None)
        self.assertEqual((self.old_bill.status, self.old_bill.amount_paid), ("paid", Decimal("230")))
        self.assertEqual((now_bill.status, now_bill.balance), ("partial", Decimal("160")))

    def test_amount_more_than_ticked_months_refused(self):
        months = self.api.get(self.url()).json()["months"]
        r = self.api.post(self.url(), {"bill_ids": [months[0]["bill_id"]], "amount": "300", "method": "cash"}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("amount", r.json())
        self.assertFalse(Payment.objects.exists())

    def test_other_customers_bill_or_paid_bill_refused(self):
        other = make_customer(self.org, self.cable, mobile="9000000702", name="Other")
        other_bill = get_or_create_bill(other, self.last)
        r = self.api.post(self.url(), {"bill_ids": [other_bill.id], "amount": "230", "method": "cash"}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertFalse(Payment.objects.exists())

    def test_other_operator_cannot_see_months(self):
        org2 = make_org("CM2")
        intruder = client_for(make_user("cm2_owner", Roles.OWNER, org2))
        self.assertEqual(intruder.get(self.url()).status_code, 404)

    def test_broadband_has_no_months_and_cannot_post(self):
        bb = make_customer(self.org, self.net, mobile="9000000703", name="Net", valid_until=self.today)
        self.assertEqual(self.api.get(self.url(bb)).json()["months"], [])
        r = self.api.post(self.url(bb), {"bill_ids": [self.old_bill.id], "amount": "230", "method": "cash"}, format="json")
        self.assertEqual(r.status_code, 400)


class OlderDueListTests(CableMonthsTests):
    def test_customer_list_shows_older_due(self):
        rows = self.api.get("/api/customers").json()
        rows = rows["results"] if isinstance(rows, dict) else rows
        row = next(r for r in rows if r["id"] == self.cust.id)
        self.assertEqual(row["older_due"], "230.00")
        months = self.api.get(self.url()).json()["months"]
        self.api.post(self.url(), {"bill_ids": [m["bill_id"] for m in months], "amount": "460", "method": "cash"}, format="json")
        rows = self.api.get("/api/customers").json()
        rows = rows["results"] if isinstance(rows, dict) else rows
        self.assertEqual(next(r for r in rows if r["id"] == self.cust.id)["older_due"], "0.00")


class OldDueTests(TestCase):
    """Old dues typed while collecting: months before the customer was in LCO Desk."""

    def setUp(self):
        cache.clear()
        self.today = timezone.localdate()
        self.this = month_start(self.today)
        self.org = make_org("OD1", sms_credits=20, require_checkin_for_collection=False, require_gps_for_collection=False)
        self.cable, _ = make_plans(self.org)
        self.agent = make_user("od1_agent", Roles.AGENT, self.org)
        self.cust = make_customer(self.org, self.cable, mobile="9000000801", name="Meena")
        self.api = client_for(self.agent)
        self.url = f"/api/customers/{self.cust.id}/months"
        get_or_create_bill(self.cust, self.this)  # joined this month: only this month in LCO Desk

    def ym(self, months_back):
        d = self.this
        for _ in range(months_back):
            d = month_start(d - timedelta(days=1))
        return d

    def test_first_month_reported(self):
        self.assertEqual(self.api.get(self.url).json()["first_month"], self.this.isoformat())

    def test_this_month_plus_two_old_months_one_receipt(self):
        cur = self.api.get(self.url).json()["months"][0]["bill_id"]
        r = self.api.post(self.url, {"bill_ids": [cur], "amount": "660", "method": "cash", "old_dues": [
            {"period": self.ym(1).strftime("%Y-%m"), "amount": "230"},
            {"period": self.ym(2).strftime("%Y-%m"), "amount": "200"}]}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        pays = list(Payment.objects.filter(customer=self.cust).order_by("bill__period"))
        self.assertEqual([p.bill.period for p in pays], [self.ym(2), self.ym(1), self.this])
        self.assertEqual([p.amount for p in pays], [Decimal("200"), Decimal("230"), Decimal("230")])
        self.assertEqual(len({p.group_ref for p in pays}), 1)
        self.assertEqual(AuditLog.objects.filter(action="old_due_added").count(), 2)
        self.assertEqual(SmsMessage.objects.filter(customer=self.cust, kind="payment_receipt").count(), 1)

    def test_only_old_due_when_this_month_already_paid(self):
        Bill.objects.filter(customer=self.cust, period=self.this).update(status="paid", amount_paid=Decimal("230"))
        r = self.api.post(self.url, {"bill_ids": [], "amount": "230", "method": "upi",
                                     "old_dues": [{"period": self.ym(1).strftime("%Y-%m"), "amount": "230"}]}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(Bill.objects.get(customer=self.cust, period=self.ym(1)).status, "paid")

    def test_short_payment_pays_old_due_first_and_rest_stays_unpaid(self):
        cur = self.api.get(self.url).json()["months"][0]["bill_id"]
        r = self.api.post(self.url, {"bill_ids": [cur], "amount": "300", "method": "cash",
                                     "old_dues": [{"period": self.ym(1).strftime("%Y-%m"), "amount": "230"}]}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(Bill.objects.get(customer=self.cust, period=self.ym(1)).status, "paid")
        self.assertEqual(Bill.objects.get(customer=self.cust, period=self.this).balance, Decimal("160"))

    def test_refused_months(self):
        cur = self.api.get(self.url).json()["months"][0]["bill_id"]
        bad = [
            [{"period": self.this.strftime("%Y-%m"), "amount": "230"}],                    # already in LCO Desk
            [{"period": (self.this + timedelta(days=40)).strftime("%Y-%m"), "amount": "230"}],  # future
            [{"period": self.ym(30).strftime("%Y-%m"), "amount": "230"}],                  # older than 2 years
            [{"period": self.ym(1).strftime("%Y-%m"), "amount": "0"}],                     # no amount
            [{"period": self.ym(1).strftime("%Y-%m"), "amount": "230"},
             {"period": self.ym(1).strftime("%Y-%m"), "amount": "230"}],                   # twice
            [{"period": "garbage", "amount": "230"}],
        ]
        for old in bad:
            r = self.api.post(self.url, {"bill_ids": [cur], "amount": "230", "method": "cash", "old_dues": old}, format="json")
            self.assertEqual(r.status_code, 400, (old, r.content))
            self.assertIn("old_dues", r.json())
        self.assertFalse(Payment.objects.exists())
        self.assertEqual(Bill.objects.filter(customer=self.cust).count(), 1)  # nothing half-saved

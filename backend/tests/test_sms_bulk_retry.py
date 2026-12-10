"""Failed SMS: pick many (or all failed) and send again from the SMS Log."""
from datetime import date
from decimal import Decimal

from django.test import TestCase

from billing.models import Bill, Payment
from core.audit import AuditLog
from core.permissions import Roles
from customers.models import Customer
from notifications.models import SmsMessage

from .helpers import client_for, make_customer, make_org, make_plans, make_user


class BulkRetryTests(TestCase):
    def setUp(self):
        self.org = make_org("BR1")
        self.owner = make_user("br_owner", Roles.OWNER, org=self.org)
        self.manager = make_user("br_manager", Roles.MANAGER, org=self.org)
        self.agent = make_user("br_agent", Roles.AGENT, org=self.org)
        cable, _ = make_plans(self.org)
        self.cust = make_customer(self.org, cable, mobile="9111111111", name="Ravi")
        self.unpaid = Bill.objects.create(organization=self.org, customer=self.cust, period=date(2026, 11, 1),
                                          amount_due=Decimal("200"), due_date=date(2026, 11, 20))
        self.paid = Bill.objects.create(organization=self.org, customer=self.cust, period=date(2026, 10, 1),
                                        amount_due=Decimal("200"), due_date=date(2026, 10, 20), status=Bill.Status.PAID)
        self.cancelled_pay = Payment.objects.create(organization=self.org, bill=self.unpaid, customer=self.cust,
                                                    amount=Decimal("50"), collected_by=self.agent, receipt_no="R1",
                                                    status=Payment.Status.CANCELLED)
        self.n = 0

    def sms(self, kind="due_reminder", status="failed", org=None, **kw):
        self.n += 1
        return SmsMessage.objects.create(organization=org or self.org, kind=kind, to_mobile="9111111111", body="x",
                                         customer=self.cust if org is None else None, status=status, attempts=3,
                                         last_error="gateway down", dedupe_key=f"d{self.n}", **kw)

    def test_selected_ids_queued_and_unsafe_ones_skipped(self):
        ok1 = self.sms(bill=self.unpaid)
        ok2 = self.sms(kind="payment_receipt")
        paid_reminder = self.sms(bill=self.paid)
        cancelled_receipt = self.sms(kind="payment_receipt", payment=self.cancelled_pay)
        sent = self.sms(status="sent")
        other_org = self.sms(org=make_org("BR2"))
        r = client_for(self.manager).post("/api/sms-logs/retry-failed", {"ids": [
            ok1.id, ok2.id, paid_reminder.id, cancelled_receipt.id, sent.id, other_org.id]}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        body = r.json()
        self.assertEqual((body["queued"], body["skipped_cancelled"], body["skipped_paid"]), (2, 1, 1))
        self.assertIn("balance", body)
        for m, st in ((ok1, "pending"), (ok2, "pending"), (paid_reminder, "failed"), (cancelled_receipt, "failed"),
                      (sent, "sent"), (other_org, "failed")):
            m.refresh_from_db()
            self.assertEqual(m.status, st, m.id)
        ok1.refresh_from_db()
        self.assertEqual((ok1.attempts, ok1.last_error), (0, ""))
        self.assertTrue(AuditLog.objects.filter(action="sms_retry_bulk", organization=self.org).exists())
        # second tap: nothing left to queue
        r = client_for(self.manager).post("/api/sms-logs/retry-failed", {"ids": [ok1.id, ok2.id]}, format="json")
        self.assertEqual(r.json()["queued"], 0)

    def test_all_failed_with_filters(self):
        self.sms(bill=self.unpaid)
        self.sms(kind="payment_receipt")
        self.sms(status="sent")
        r = client_for(self.owner).post("/api/sms-logs/retry-failed",
                                        {"all": True, "kind": "due_reminder", "status": "sent"}, format="json")
        self.assertEqual(r.json()["queued"], 1)  # status in the body is ignored: only failed ones
        self.assertEqual(SmsMessage.objects.filter(status="failed").count(), 1)

    def test_switched_off_customer_reminder_skipped(self):
        m = self.sms(bill=self.unpaid)
        Customer.objects.filter(pk=self.cust.pk).update(status=Customer.Status.INACTIVE)
        r = client_for(self.owner).post("/api/sms-logs/retry-failed", {"ids": [m.id]}, format="json")
        self.assertEqual((r.json()["queued"], r.json()["skipped_paid"]), (0, 1))

    def test_bad_input_and_permissions(self):
        c = client_for(self.owner)
        self.assertEqual(c.post("/api/sms-logs/retry-failed", {"ids": []}, format="json").status_code, 400)
        self.assertEqual(c.post("/api/sms-logs/retry-failed", {"ids": ["x"]}, format="json").status_code, 400)
        self.assertEqual(c.post("/api/sms-logs/retry-failed", {"ids": list(range(1001))}, format="json").status_code, 400)
        self.assertEqual(c.post("/api/sms-logs/retry-failed", {"all": "true"}, format="json").status_code, 400)
        m = self.sms()
        self.assertEqual(client_for(self.agent).post("/api/sms-logs/retry-failed", {"ids": [m.id]},
                                                     format="json").status_code, 403)
        self.assertEqual(self.client.post("/api/sms-logs/retry-failed", {"ids": [m.id]}).status_code, 401)

    def test_single_retry_refuses_paid_reminder(self):
        m = self.sms(bill=self.paid)
        r = client_for(self.owner).post(f"/api/sms-logs/{m.id}/retry")
        self.assertEqual(r.status_code, 400)
        m.refresh_from_db()
        self.assertEqual(m.status, "failed")

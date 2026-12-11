"""Receipts (verify code, balance after, retries / offline sync) and cash handover."""
from datetime import timedelta
from decimal import Decimal

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from billing.models import CashHandover, Payment
from billing.services import generate_bills
from core.permissions import Roles
from tracking.models import DutySession

from .helpers import client_for, first_of_this_month, make_customer, make_org, make_plans, make_user

GPS = {"latitude": 12.69, "longitude": 79.98, "accuracy": 10}


class Base(TestCase):
    org_kwargs = {"require_checkin_for_collection": False}

    def setUp(self):
        self.org = make_org("RC1", **self.org_kwargs)
        self.owner = make_user("rc_owner", Roles.OWNER, org=self.org)
        self.manager = make_user("rc_mgr", Roles.MANAGER, org=self.org)
        self.agent = make_user("rc_agent", Roles.AGENT, org=self.org)
        self.agent2 = make_user("rc_agent2", Roles.AGENT, org=self.org)
        cable, _ = make_plans(self.org)
        self.cust = make_customer(self.org, cable, mobile="9000000501", stb_number="RC-STB-1", name="Ramesh Kumar")
        self.cust2 = make_customer(self.org, cable, mobile="9000000502", stb_number="RC-STB-2")
        generate_bills(first_of_this_month(), organization=self.org)
        self.a = client_for(self.agent)

    def pay(self, client=None, **kw):
        body = {"customer_id": self.cust.id, "amount": "50", "method": "cash", **GPS, **kw}
        return (client or self.a).post("/api/payments", body, format="json")


class ReceiptTests(Base):
    def test_receipt_has_verify_code_balance_and_box(self):
        r = self.pay()
        self.assertEqual(r.status_code, 201, r.content)
        d = r.json()
        self.assertEqual(len(d["verify_code"]), 10)
        self.assertEqual(d["customer_stb"], "RC-STB-1")
        bill = Payment.objects.get(pk=d["id"]).bill
        self.assertEqual(Decimal(d["balance_after"]), bill.balance)

    def test_same_tap_twice_saves_once(self):
        ref = "a1b2c3d4-0001"
        r1 = self.pay(client_ref=ref)
        r2 = self.pay(client_ref=ref)
        self.assertEqual((r1.status_code, r2.status_code), (201, 200))
        self.assertEqual(r1.json()["id"], r2.json()["id"])
        self.assertEqual(Payment.objects.filter(client_ref=ref).count(), 1)
        # another person cannot "replay" someone else's receipt
        r3 = self.pay(client=client_for(self.agent2), client_ref=ref)
        self.assertEqual(r3.status_code, 400)

    def test_bad_client_ref_refused(self):
        self.assertEqual(self.pay(client_ref="x").status_code, 400)
        self.assertEqual(self.pay(client_ref="bad ref with spaces!").status_code, 400)

    def test_offline_time_limits(self):
        now = timezone.now()
        r = self.pay(client_ref="offline-0001", offline_collected_at=(now - timedelta(hours=5)).isoformat())
        self.assertEqual(r.status_code, 201, r.content)
        self.assertIsNotNone(r.json()["offline_collected_at"])
        r = self.pay(customer_id=self.cust2.id, client_ref="offline-0002",
                     offline_collected_at=(now - timedelta(days=4)).isoformat())
        self.assertEqual(r.status_code, 400)
        self.assertIn("3 days", str(r.content))
        r = self.pay(customer_id=self.cust2.id, client_ref="offline-0003",
                     offline_collected_at=(now + timedelta(hours=2)).isoformat())
        self.assertEqual(r.status_code, 400)


class OfflineDutyTests(Base):
    org_kwargs = {"require_checkin_for_collection": True}

    def test_offline_payment_checks_the_duty_at_collection_time(self):
        now = timezone.now()
        DutySession.objects.create(organization=self.org, user=self.agent, started_at=now - timedelta(hours=6),
                                   ended_at=now - timedelta(hours=1))  # checked out since
        r = self.pay(client_ref="offline-duty-01", offline_collected_at=(now - timedelta(hours=3)).isoformat())
        self.assertEqual(r.status_code, 201, r.content)
        # collected before check-in: refused
        r = self.pay(customer_id=self.cust2.id, client_ref="offline-duty-02",
                     offline_collected_at=(now - timedelta(hours=8)).isoformat())
        self.assertEqual(r.status_code, 400)
        self.assertIn("duty", r.json())
        # online now, checked out: refused as before
        self.assertEqual(self.pay(customer_id=self.cust2.id).status_code, 400)


class VerifyTests(Base):
    def test_public_verify_masks_and_hides_mobile(self):
        code = self.pay().json()["verify_code"]
        anon = APIClient()
        r = anon.get(f"/api/receipts/verify/{code}")
        self.assertEqual(r.status_code, 200, r.content)
        d = r.json()
        self.assertEqual(d["customer"], "Ra**** Ku***")
        self.assertEqual(d["status"], "valid")
        self.assertNotIn("9000000501", r.content.decode())
        self.assertNotIn("RC-STB-1", r.content.decode())
        self.assertEqual(anon.get(f"/api/receipts/verify/{code.lower()}").status_code, 200)
        self.assertEqual(anon.get("/api/receipts/verify/AAAAAAAAAA").status_code, 404)
        self.assertEqual(anon.get("/api/receipts/verify/../../x").status_code, 404)
        # cancelled receipts say so
        pid = Payment.objects.get(verify_code=code).id
        client_for(self.owner).post(f"/api/payments/{pid}/cancel", {"reason": "wrong customer"}, format="json")
        self.assertEqual(anon.get(f"/api/receipts/verify/{code}").json()["status"], "cancelled")


class CashTests(Base):
    def summary(self, user):
        r = client_for(user).get("/api/cash/summary")
        self.assertEqual(r.status_code, 200, r.content)
        return {row["user_id"]: row for row in r.json()["rows"]}

    def test_cash_in_hand_and_handover_chain(self):
        self.pay(amount="100")
        self.pay(customer_id=self.cust2.id, amount="40", method="upi")  # UPI is not cash in hand
        rows = self.summary(self.owner)
        self.assertNotIn(self.owner.id, rows)
        self.assertEqual(Decimal(rows[self.agent.id]["in_hand"]), Decimal("100"))
        self.assertEqual(Decimal(rows[self.agent.id]["today_collected"]), Decimal("100"))

        m = client_for(self.manager)
        r = m.post("/api/cash-handovers", {"agent_id": self.agent.id, "amount": "60"}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        r = m.post("/api/cash-handovers", {"agent_id": self.agent.id, "amount": "41"}, format="json")
        self.assertEqual(r.status_code, 400)  # only 40 left
        rows = self.summary(self.owner)
        self.assertEqual(Decimal(rows[self.agent.id]["in_hand"]), Decimal("40"))
        self.assertEqual(Decimal(rows[self.manager.id]["in_hand"]), Decimal("60"))  # manager holds it now

        o = client_for(self.owner)
        r = o.post("/api/cash-handovers", {"agent_id": self.manager.id, "amount": "60"}, format="json")
        self.assertEqual(r.status_code, 201)
        self.assertEqual(Decimal(self.summary(self.owner)[self.manager.id]["in_hand"]), Decimal("0"))

        # owner cancels a wrong entry: cash goes back to the manager
        hid = r.json()["id"]
        self.assertEqual(m.post(f"/api/cash-handovers/{hid}/cancel", {"reason": "typo"}, format="json").status_code, 403)
        r = o.post(f"/api/cash-handovers/{hid}/cancel", {"reason": "typo"}, format="json")
        self.assertEqual(r.json()["status"], "cancelled")
        self.assertEqual(Decimal(self.summary(self.owner)[self.manager.id]["in_hand"]), Decimal("60"))

    def test_field_staff_see_only_themselves_and_cannot_record(self):
        self.pay(amount="30")
        rows = self.summary(self.agent)
        self.assertEqual(list(rows), [self.agent.id])
        r = self.a.post("/api/cash-handovers", {"agent_id": self.agent2.id, "amount": "1"}, format="json")
        self.assertEqual(r.status_code, 403)
        client_for(self.owner).post("/api/cash-handovers", {"agent_id": self.agent.id, "amount": "30"}, format="json")
        self.assertEqual(len(client_for(self.agent2).get("/api/cash-handovers").json()), 0)
        self.assertEqual(len(self.a.get("/api/cash-handovers").json()), 1)

    def test_no_self_receipt_and_no_other_operator(self):
        m = client_for(self.manager)
        self.pay(client=m, amount="20")
        r = m.post("/api/cash-handovers", {"agent_id": self.manager.id, "amount": "20"}, format="json")
        self.assertEqual(r.status_code, 400)
        other = make_org("RC2")
        stranger = make_user("rc2_agent", Roles.AGENT, org=other)
        r = client_for(self.owner).post("/api/cash-handovers", {"agent_id": stranger.id, "amount": "1"},
                                        format="json")
        self.assertEqual(r.status_code, 400)
        self.assertFalse(CashHandover.objects.exists())


class ReceiptsTabAndGstinTests(Base):
    """Customers -> Receipts lists by date; receipts carry the operator GSTIN only when there is one."""

    def test_receipts_between_dates_and_scope(self):
        p1 = self.pay(amount="30").json()
        p2 = self.pay(client=client_for(self.agent2), customer_id=self.cust2.id, amount="40").json()
        today = timezone.localdate().isoformat()
        q = {"collected_at__date__gte": today, "collected_at__date__lte": today}
        ids = {p["id"] for p in client_for(self.owner).get("/api/payments", q).json()}
        self.assertEqual(ids, {p1["id"], p2["id"]})
        # An agent only sees their own receipts.
        self.assertEqual([p["id"] for p in self.a.get("/api/payments", q).json()], [p1["id"]])
        row = client_for(self.owner).get("/api/payments", q).json()[0]
        for key in ("customer_mobile", "customer_lang", "customer_stb", "operator_name", "operator_gstin"):
            self.assertIn(key, row)
        old = (timezone.localdate() - timedelta(days=3)).isoformat()
        self.assertEqual(client_for(self.owner).get("/api/payments", {"collected_at__date__gte": old,
                                                                       "collected_at__date__lte": old}).json(), [])

    def test_operator_gstin_only_when_set(self):
        p = self.pay(amount="30").json()
        self.assertEqual(p["operator_gstin"], "")
        self.assertEqual(APIClient().get(f"/api/receipts/verify/{p['verify_code']}").json()["operator_gstin"], "")
        self.org.gstin = "33ABCDE1234F1Z5"
        self.org.save()
        p2 = client_for(self.owner).get(f"/api/payments/{p['id']}").json()
        self.assertEqual(p2["operator_gstin"], "33ABCDE1234F1Z5")
        self.assertEqual(APIClient().get(f"/api/receipts/verify/{p['verify_code']}").json()["operator_gstin"], "33ABCDE1234F1Z5")

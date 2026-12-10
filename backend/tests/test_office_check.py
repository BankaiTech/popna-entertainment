"""UPI / card receipts from field staff: the office confirms them, and "Not received" becomes cash the agent owes."""
from decimal import Decimal

from billing.models import Payment
from core.permissions import Roles
from tests.helpers import client_for, make_org, make_user
from tests.test_receipts_cash import Base


class OfficeCheckTests(Base):
    def in_hand(self, user):
        rows = {r["user_id"]: r for r in client_for(self.owner).get("/api/cash/summary").json()["rows"]}
        return Decimal(rows[user.id]["in_hand"])

    def check(self, user, ids, result):
        return client_for(user).post("/api/payments/office-check", {"ids": ids, "result": result}, format="json")

    def test_only_field_staff_non_cash_needs_a_check(self):
        cash = self.pay(amount="30").json()
        upi = self.pay(customer_id=self.cust2.id, amount="40", method="upi").json()
        self.assertEqual((cash["office_check"], upi["office_check"]), ("none", "pending"))
        card = self.pay(client=client_for(self.agent2), amount="20", method="card").json()
        self.assertEqual(card["office_check"], "pending")
        # Owner / manager entering UPI themselves: nothing to check.
        mgr = self.pay(client=client_for(self.manager), amount="10", method="upi").json()
        self.assertEqual(mgr["office_check"], "none")
        r = client_for(self.owner).get("/api/payments/to-check").json()
        self.assertEqual((r["count"], Decimal(str(r["total"]))), (2, Decimal("60")))
        self.assertEqual([p["id"] for p in r["results"]], [upi["id"], card["id"]])
        s = client_for(self.manager).get("/api/payments/to-check?summary=1").json()
        self.assertEqual((s["count"], "results" in s), (2, False))

    def test_received_and_not_received_move_cash_correctly(self):
        self.pay(amount="100")
        upi = self.pay(customer_id=self.cust2.id, amount="40", method="upi").json()
        self.assertEqual(self.in_hand(self.agent), Decimal("100"))  # pending UPI is not cash

        r = self.check(self.manager, [upi["id"]], "not_received")
        self.assertEqual(r.json(), {"updated": 1, "skipped": 0})
        self.assertEqual(self.in_hand(self.agent), Decimal("140"))  # agent now owes the 40 as cash
        # The office can collect it through the normal handover.
        r = client_for(self.owner).post("/api/cash-handovers", {"agent_id": self.agent.id, "amount": "140"}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(self.in_hand(self.agent), Decimal("0"))

        # A manager cannot overturn the decision; the owner can.
        self.assertEqual(self.check(self.manager, [upi["id"]], "received").json(), {"updated": 0, "skipped": 1})
        self.assertEqual(self.check(self.owner, [upi["id"]], "received").json(), {"updated": 1, "skipped": 0})
        p = Payment.objects.get(pk=upi["id"])
        self.assertEqual((p.office_check, p.office_checked_by_id), ("received", self.owner.id))
        self.assertEqual(self.in_hand(self.agent), Decimal("-40"))  # handed over 40 more than owed now: shown in red
        from core.models import AuditLog
        self.assertEqual(AuditLog.objects.filter(action="payment_office_check").count(), 2)
        # Received / pending lists are now empty.
        self.assertEqual(client_for(self.owner).get("/api/payments/to-check").json()["count"], 0)

    def test_field_staff_cannot_check_and_see_status_of_own_receipts(self):
        upi = self.pay(amount="40", method="upi").json()
        for u in (self.agent, self.agent2):
            self.assertEqual(self.check(u, [upi["id"]], "received").status_code, 403)
            self.assertEqual(client_for(u).get("/api/payments/to-check").status_code, 403)
        self.assertEqual(Payment.objects.get(pk=upi["id"]).office_check, "pending")
        self.check(self.owner, [upi["id"]], "not_received")
        mine = self.a.get(f"/api/payments/{upi['id']}").json()
        self.assertEqual(mine["office_check"], "not_received")

    def test_bad_input_cancelled_and_other_operator_are_ignored(self):
        upi = self.pay(amount="40", method="upi").json()
        cash = self.pay(customer_id=self.cust2.id, amount="30").json()
        for body in ({"ids": [upi["id"]], "result": "maybe"}, {"ids": [], "result": "received"},
                     {"ids": "1", "result": "received"}, {"ids": [True], "result": "received"},
                     {"ids": list(range(1, 202)), "result": "received"}):
            r = client_for(self.owner).post("/api/payments/office-check", body, format="json")
            self.assertEqual(r.status_code, 400, body)
        # Cash receipts have nothing to check.
        self.assertEqual(self.check(self.owner, [cash["id"]], "not_received").json(), {"updated": 0, "skipped": 1})
        # Another operator's owner cannot touch it.
        org2 = make_org("RC2")
        other = make_user("rc2_owner", Roles.OWNER, org=org2)
        self.assertEqual(self.check(other, [upi["id"]], "not_received").json(), {"updated": 0, "skipped": 1})
        self.assertEqual(client_for(other).get("/api/payments/to-check").json()["count"], 0)
        # A cancelled receipt leaves the list and is never checked.
        client_for(self.owner).post(f"/api/payments/{upi['id']}/cancel", {"reason": "wrong customer"}, format="json")
        self.assertEqual(client_for(self.owner).get("/api/payments/to-check").json()["count"], 0)
        self.assertEqual(self.check(self.owner, [upi["id"]], "not_received").json(), {"updated": 0, "skipped": 1})
        self.assertEqual(Payment.objects.get(pk=upi["id"]).office_check, "pending")

    def test_cancelling_a_not_received_upi_removes_it_from_cash(self):
        upi = self.pay(amount="40", method="upi").json()
        self.check(self.owner, [upi["id"]], "not_received")
        self.assertEqual(self.in_hand(self.agent), Decimal("40"))
        client_for(self.owner).post(f"/api/payments/{upi['id']}/cancel", {"reason": "duplicate"}, format="json")
        self.assertEqual(self.in_hand(self.agent), Decimal("0"))

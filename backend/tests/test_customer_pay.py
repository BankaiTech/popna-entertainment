"""Customer app: pay the bill online to the operator's own Cashfree merchant (portal/views.py pay*)."""
from decimal import Decimal
from unittest import mock

from django.core.cache import cache
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from billing import online
from billing.models import OnlineOrder, Payment
from billing.services import get_or_create_bill, record_payment
from core.permissions import Roles

from .helpers import first_of_this_month, make_customer, make_org, make_plans, make_user
from .test_online_pay import PARTNER, FakeCashfree


def anon():
    c = APIClient()
    c.defaults["HTTP_X_FORWARDED_FOR"] = "10.9.8.7"
    return c


@override_settings(**PARTNER, CUSTOMER_PAY_RETURN_URL="https://lcodesk.in/customer/dashboard")
class CustomerPayTests(TestCase):
    def setUp(self):
        cache.clear()
        self.org = make_org("CPY", online_pay_enabled=True, cashfree_merchant_id="MERCH-CPY",
                            contact_phone="9876511111", require_checkin_for_collection=False,
                            require_gps_for_collection=False)
        self.cable, _ = make_plans(self.org)
        self.ravi = make_customer(self.org, self.cable, mobile="9000000301", name="Ravi", stb_number="STB301")
        self.kumar = make_customer(self.org, self.cable, mobile="9000000302", name="Kumar", stb_number="STB302")
        self.bill = get_or_create_bill(self.ravi, first_of_this_month())
        get_or_create_bill(self.kumar, first_of_this_month())
        self.agent = make_user("cpy_agent", Roles.AGENT, self.org)
        self.cf = FakeCashfree()
        p = mock.patch("billing.cashfree_partner.requests.request", self.cf)
        p.start()
        self.addCleanup(p.stop)

    def client_for_customer(self, mobile="9000000301", box="STB301"):
        r = anon().post("/api/customer/auth/login", {"mobile": mobile, "box_number": box}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        c = anon()
        c.credentials(HTTP_AUTHORIZATION=f"Bearer {r.json()['access']}")
        return c

    def test_pay_online_full_flow(self):
        c = self.client_for_customer()
        info = c.get("/api/customer/pay").json()
        self.assertEqual(info["state"], "due")
        self.assertEqual(Decimal(info["amount"]), self.bill.balance)

        r = c.post("/api/customer/pay", {"amount": "1"}, format="json")      # amount from the client is ignored
        self.assertEqual(r.status_code, 201, r.content)
        body = r.json()
        order = OnlineOrder.objects.get(order_id=body["order_id"])
        self.assertEqual(order.amount, self.bill.balance)
        self.assertIsNone(order.sticker)
        sent = self.cf.calls[-1][3]
        self.assertEqual(sent["order_meta"]["return_url"],
                         f"https://lcodesk.in/customer/dashboard?order_id={order.order_id}")
        self.assertEqual(self.cf.calls[-1][2]["x-partner-merchantid"], "MERCH-CPY")

        # Not paid yet: still waiting.
        self.assertEqual(c.get(f"/api/customer/pay/orders/{order.order_id}").json()["status"], "created")
        self.cf.pay(order.order_id)
        done = c.get(f"/api/customer/pay/orders/{order.order_id}").json()
        self.assertEqual(done["status"], "paid")
        self.assertTrue(done["receipt_no"])
        pay = Payment.objects.get(online_order=order)
        self.assertEqual(pay.method, Payment.Method.ONLINE)
        self.assertEqual(c.get("/api/customer/pay").json()["state"], "nothing_due")

    def test_cannot_see_another_customers_order(self):
        order, _ = online.start_customer_order(self.ravi)
        other = self.client_for_customer("9000000302", "STB302")
        self.assertEqual(other.get(f"/api/customer/pay/orders/{order.order_id}").status_code, 404)
        self.assertEqual(anon().get(f"/api/customer/pay/orders/{order.order_id}").status_code, 401)

    def test_unavailable_when_operator_not_set_up(self):
        self.org.cashfree_merchant_id = ""
        self.org.save()
        c = self.client_for_customer()
        self.assertEqual(c.get("/api/customer/pay").json(), {"state": "unavailable"})
        self.assertEqual(c.post("/api/customer/pay").status_code, 409)
        self.assertFalse(OnlineOrder.objects.exists())

    def test_nothing_due(self):
        record_payment(user=self.agent, customer=self.ravi, amount=self.bill.balance, method="cash", bill=self.bill)
        c = self.client_for_customer()
        self.assertEqual(c.get("/api/customer/pay").json(), {"state": "nothing_due"})
        self.assertEqual(c.post("/api/customer/pay").status_code, 409)

    def test_paid_in_cash_meanwhile_is_refunded(self):
        c = self.client_for_customer()
        oid = c.post("/api/customer/pay").json()["order_id"]
        record_payment(user=self.agent, customer=self.ravi, amount=self.bill.balance, method="cash", bill=self.bill)
        self.cf.pay(oid)
        with self.captureOnCommitCallbacks(execute=True):
            status = c.get(f"/api/customer/pay/orders/{oid}").json()["status"]
        self.assertIn(status, ("refund_pending", "refunded"))
        self.assertEqual(len(self.cf.refunds), 1)

    def test_sticker_page_still_works(self):
        first, _ = online.create_batch(1)
        from billing.models import PaySticker
        s = PaySticker.objects.get(number=first)
        online.link_sticker(user=self.agent, customer=self.kumar, code=s.code)
        r = anon().post(f"/api/pay/{s.code}/order", format="json")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(self.cf.calls[-1][3]["order_meta"]["return_url"],
                         f"https://lcodesk.in/p/{s.code}?order_id={r.json()['order_id']}")

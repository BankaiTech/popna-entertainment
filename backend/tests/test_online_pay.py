"""Customers pay their operator by the QR sticker on the box (billing/online.py, billing/pay_views.py).

Money rules: the amount comes from the server; a payment exists only after Cashfree says PAID for exactly that
amount; paid twice (cash the same day) = automatic refund; staff can't fake an "online" payment.
Privacy: the public page shows a masked name and the last 4 of the box only.
"""
import json
from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from billing import online
from billing.models import Bill, OnlineOrder, Payment, PaySticker
from billing.services import get_or_create_bill, record_payment
from core.permissions import Roles
from notifications.models import SmsMessage

from .helpers import client_for, first_of_this_month, make_customer, make_org, make_plans, make_user

PARTNER = dict(CASHFREE_PARTNER_API_KEY="partner-key-123", CASHFREE_PARTNER_ENV="sandbox",
               CASHFREE_PARTNER_BASE_URL="https://cf.test/pg", PAY_PAGE_BASE_URL="https://lcodesk.in/p",
               PAY_NOTIFY_URL="https://api.lcodesk.in/api/pay/webhook")


class FakeCashfree:
    """Stands in for requests.request inside billing/cashfree_partner.py."""

    def __init__(self):
        self.orders, self.refunds, self.calls = {}, [], []
        self.down = False
        self.refuse_refunds = False        # Cashfree refuses refunds (e.g. low merchant balance)
        self.refund_state = {}             # refund_id -> PENDING / SUCCESS / CANCELLED

    def __call__(self, method, url, headers=None, json=None, timeout=None):  # noqa: A002 - same as requests
        self.calls.append((method, url, dict(headers or {}), json))
        if self.down:
            import requests
            raise requests.ConnectionError("down")
        path = url.replace("https://cf.test/pg", "")
        if method == "POST" and path == "/orders":
            self.orders[json["order_id"]] = {"order_id": json["order_id"], "order_amount": json["order_amount"],
                                             "order_status": "ACTIVE"}
            return _resp(200, {**self.orders[json["order_id"]], "payment_session_id": "session_" + json["order_id"]})
        if method == "GET" and "/refunds/" in path:
            rid = path.rsplit("/", 1)[1]
            return _resp(200, {"refund_id": rid, "refund_status": self.refund_state.get(rid, "PENDING")})
        if method == "GET" and path.startswith("/orders/"):
            order = self.orders.get(path.split("/")[2])
            return _resp(200, order) if order else _resp(404, {"message": "order not found"})
        if method == "POST" and path.endswith("/refunds"):
            if self.refuse_refunds:
                return _resp(400, {"message": "insufficient balance in merchant account"})
            self.refunds.append((path.split("/")[2], json))
            return _resp(200, {"refund_id": json["refund_id"], "refund_status": "PENDING"})
        return _resp(404, {"message": "unknown"})

    def pay(self, order_id, amount=None):
        self.orders[order_id]["order_status"] = "PAID"
        if amount is not None:
            self.orders[order_id]["order_amount"] = amount


def _resp(code, body):
    r = mock.Mock()
    r.status_code = code
    r.content = json.dumps(body).encode()
    r.json.return_value = body
    return r


@override_settings(**PARTNER)
class OnlinePayTests(TestCase):
    def setUp(self):
        cache.clear()
        self.org = make_org("OP1", online_pay_enabled=True, cashfree_merchant_id="MERCH1",
                            contact_phone="9876511111")
        self.cable, self.net = make_plans(self.org)
        self.customer = make_customer(self.org, self.cable, name="Ravi Kumar", mobile="9123456789",
                                      stb_number="STB00123456", address_line1="12 Temple Street")
        self.bill = get_or_create_bill(self.customer, first_of_this_month())
        self.owner = make_user("op_owner", Roles.OWNER, self.org)
        self.agent = make_user("op_agent", Roles.AGENT, self.org)
        first, _ = online.create_batch(3, "roll A")
        self.sticker = PaySticker.objects.get(number=first)
        self.other_sticker = PaySticker.objects.get(number=first + 1)
        online.link_sticker(user=self.agent, customer=self.customer, code=self.sticker.code)
        self.sticker.refresh_from_db()
        self.cf = FakeCashfree()
        patcher = mock.patch("billing.cashfree_partner.requests.request", self.cf)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.web = APIClient()

    def page(self, sticker=None):
        return self.web.get(f"/api/pay/{(sticker or self.sticker).code}")

    def start(self, **data):
        return self.web.post(f"/api/pay/{self.sticker.code}/order", data, format="json")

    # ── public page ──
    def test_page_shows_masked_details_and_full_amount_only(self):
        r = self.page()
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual(body["state"], "due")
        self.assertEqual(body["customer"], "R*** K")
        self.assertEqual(body["box_last4"], "3456")
        self.assertEqual(Decimal(body["amount"]), self.bill.balance)
        text = json.dumps(body)
        for secret in ("Ravi Kumar", "9123456789", "STB00123456", "Temple"):
            self.assertNotIn(secret, text)

    def test_page_states(self):
        self.assertEqual(self.page(self.other_sticker).json()["state"], "unlinked")
        self.assertEqual(self.web.get("/api/pay/nosuchcode1").status_code, 404)
        self.org.online_pay_enabled = False
        self.org.save()
        self.assertEqual(self.page().json()["state"], "unavailable")
        self.org.online_pay_enabled = True
        self.org.save()
        with override_settings(CASHFREE_PARTNER_API_KEY=""):
            self.assertEqual(self.page().json()["state"], "unavailable")
        # Stickers switched on before Cashfree KYC: linking works, paying waits for the merchant ID.
        self.org.cashfree_merchant_id = ""
        self.org.save()
        self.assertEqual(self.page().json()["state"], "unavailable")
        self.assertEqual(self.start().status_code, 409)
        self.org.cashfree_merchant_id = "MERCH1"
        self.org.save()
        record_payment(user=self.owner, customer=self.customer, amount=self.bill.balance, method="cash", bill=self.bill)
        self.assertEqual(self.page().json()["state"], "nothing_due")

    # ── paying ──
    def test_order_uses_server_amount_and_partner_headers(self):
        r = self.start(amount="1.00")  # the browser can't choose the amount
        self.assertEqual(r.status_code, 201, r.content)
        order = OnlineOrder.objects.get(order_id=r.json()["order_id"])
        self.assertEqual(order.amount, self.bill.balance)
        self.assertEqual(r.json()["payment_session_id"], "session_" + order.order_id)
        method, url, headers, body = self.cf.calls[-1]
        self.assertEqual(headers["x-partner-apikey"], "partner-key-123")
        self.assertEqual(headers["x-partner-merchantid"], "MERCH1")
        self.assertNotIn("x-client-secret", headers)
        self.assertEqual(Decimal(str(body["order_amount"])), self.bill.balance)
        self.assertEqual(body["order_meta"]["return_url"],
                         f"https://lcodesk.in/p/{self.sticker.code}?order_id={order.order_id}")
        self.assertEqual(body["customer_details"]["customer_phone"], "9123456789")
        self.assertNotIn("partner-key-123", r.content.decode())

    def test_paid_becomes_one_online_payment_with_receipt_and_sms(self):
        order_id = self.start().json()["order_id"]
        r = self.web.get(f"/api/pay/{self.sticker.code}/orders/{order_id}")
        self.assertEqual(r.json()["status"], "created")  # not paid at Cashfree yet
        self.assertFalse(Payment.objects.exists())
        self.cf.pay(order_id)
        for _ in range(3):  # return page, webhook and scheduler may all arrive
            r = self.web.get(f"/api/pay/{self.sticker.code}/orders/{order_id}")
        self.assertEqual(r.json()["status"], "paid")
        payment = Payment.objects.get()
        self.assertEqual(payment.method, Payment.Method.ONLINE)
        self.assertIsNone(payment.collected_by)
        self.assertEqual(payment.amount, Decimal("230"))
        self.assertEqual(r.json()["receipt_no"], payment.receipt_no)
        self.assertEqual(r.json()["verify_code"], payment.verify_code)
        self.bill.refresh_from_db()
        self.assertEqual(self.bill.status, Bill.Status.PAID)
        self.assertTrue(SmsMessage.objects.filter(payment=payment).exists())
        # Receipts list shows it, with an empty collector.
        rows = client_for(self.owner).get("/api/payments").json()
        rows = rows["results"] if isinstance(rows, dict) else rows
        self.assertEqual(rows[0]["method"], "online")
        self.assertEqual(rows[0]["collected_by_name"], "")
        # The money is real: the receipt can't be cancelled (refund in Cashfree instead).
        r = client_for(self.owner).post(f"/api/payments/{payment.id}/cancel", {"reason": "test"}, format="json")
        self.assertEqual(r.status_code, 400)
        payment.refresh_from_db()
        self.assertEqual(payment.status, Payment.Status.VALID)

    def test_wrong_amount_at_cashfree_is_not_paid(self):
        order_id = self.start().json()["order_id"]
        self.cf.pay(order_id, amount=1.0)
        r = self.web.get(f"/api/pay/{self.sticker.code}/orders/{order_id}")
        self.assertEqual(r.json()["status"], "created")
        self.assertFalse(Payment.objects.exists())

    def test_cash_collected_meanwhile_refunds_automatically(self):
        order_id = self.start().json()["order_id"]
        record_payment(user=self.owner, customer=self.customer, amount=self.bill.balance, method="cash", bill=self.bill)
        self.cf.pay(order_id)
        with self.captureOnCommitCallbacks(execute=True):
            self.web.get(f"/api/pay/{self.sticker.code}/orders/{order_id}")
        order = OnlineOrder.objects.get(order_id=order_id)
        self.assertEqual(order.status, OnlineOrder.Status.REFUNDED)
        self.assertEqual(self.cf.refunds[0][0], order_id)
        self.assertEqual(Decimal(str(self.cf.refunds[0][1]["refund_amount"])), Decimal("230"))
        self.assertEqual(Payment.objects.count(), 1)  # only the cash one
        rows = client_for(self.owner).get("/api/online-orders").json()
        self.assertEqual([(r["order_id"], r["status"]) for r in rows], [(order_id, "refunded")])
        self.assertEqual(client_for(self.agent).get("/api/online-orders").status_code, 403)

    def test_refund_retried_by_scheduler_when_cashfree_down(self):
        order_id = self.start().json()["order_id"]
        record_payment(user=self.owner, customer=self.customer, amount=self.bill.balance, method="cash", bill=self.bill)
        self.cf.pay(order_id)
        order = OnlineOrder.objects.get(order_id=order_id)
        self.cf.down = True  # get_order needs Cashfree: the first check fails, nothing changes
        with self.assertRaises(Exception):
            online.confirm(order)
        self.assertEqual(OnlineOrder.objects.get(pk=order.pk).status, OnlineOrder.Status.CREATED)
        self.cf.down = False
        with self.captureOnCommitCallbacks(execute=False):  # refund call "lost"
            online.confirm(order)
        order.refresh_from_db()
        self.assertEqual(order.status, OnlineOrder.Status.REFUND_PENDING)
        OnlineOrder.objects.filter(pk=order.pk).update(created_at=timezone.now() - timedelta(minutes=10))
        online.reconcile()
        order.refresh_from_db()
        self.assertEqual(order.status, OnlineOrder.Status.REFUNDED)

    def _owed_refund(self):
        order_id = self.start().json()["order_id"]
        record_payment(user=self.owner, customer=self.customer, amount=self.bill.balance, method="cash", bill=self.bill)
        self.cf.pay(order_id)
        return OnlineOrder.objects.get(order_id=order_id)

    def test_refund_retried_even_when_days_old(self):
        order = self._owed_refund()
        self.cf.refuse_refunds = True
        with self.captureOnCommitCallbacks(execute=True):
            online.confirm(order)
        order.refresh_from_db()
        self.assertEqual(order.status, OnlineOrder.Status.REFUND_PENDING)
        OnlineOrder.objects.filter(pk=order.pk).update(created_at=timezone.now() - timedelta(days=5))
        online.reconcile()                                     # still refused: stays owed, not forgotten
        order.refresh_from_db()
        self.assertEqual(order.status, OnlineOrder.Status.REFUND_PENDING)
        self.cf.refuse_refunds = False
        online.reconcile()
        order.refresh_from_db()
        self.assertEqual(order.status, OnlineOrder.Status.REFUNDED)

    def test_refund_followed_to_success_and_asked_again_if_cancelled(self):
        order = self._owed_refund()
        with self.captureOnCommitCallbacks(execute=True):
            online.confirm(order)
        order.refresh_from_db()
        self.assertEqual((order.status, order.refund_status), (OnlineOrder.Status.REFUNDED, "PENDING"))
        first_id = order.refund_id
        self.cf.refund_state[first_id] = "CANCELLED"
        online.reconcile()                                     # Cashfree cancelled it: owed again, new id
        order.refresh_from_db()
        self.assertEqual(order.status, OnlineOrder.Status.REFUND_PENDING)
        self.assertNotEqual(order.refund_id, first_id)
        OnlineOrder.objects.filter(pk=order.pk).update(created_at=timezone.now() - timedelta(minutes=10))
        online.reconcile()
        order.refresh_from_db()
        self.assertEqual(order.status, OnlineOrder.Status.REFUNDED)
        self.cf.refund_state[order.refund_id] = "SUCCESS"
        online.reconcile()
        order.refresh_from_db()
        self.assertEqual(order.refund_status, "SUCCESS")
        self.assertEqual(len(self.cf.refunds), 2)

    def test_unanswered_order_not_closed_while_cashfree_down(self):
        order_id = self.start().json()["order_id"]
        order = OnlineOrder.objects.get(order_id=order_id)
        OnlineOrder.objects.filter(pk=order.pk).update(created_at=timezone.now() - timedelta(days=3))
        self.cf.down = True
        online.reconcile()
        order.refresh_from_db()
        self.assertEqual(order.status, OnlineOrder.Status.CREATED)          # maybe paid: keep asking
        self.cf.down = False
        self.cf.pay(order_id)
        online.reconcile()
        order.refresh_from_db()
        self.assertEqual(order.status, OnlineOrder.Status.PAID)

    def test_order_expires_at_cashfree_in_30_minutes(self):
        self.start()
        body = [c[3] for c in self.cf.calls if c[0] == "POST" and c[1].endswith("/orders")][0]
        from datetime import datetime

        expiry = datetime.fromisoformat(body["order_expiry_time"])
        self.assertLess(abs((expiry - timezone.now()).total_seconds() - 1800), 60)

    def test_fake_webhook_cannot_mark_paid(self):
        order_id = self.start().json()["order_id"]
        fake = {"data": {"order": {"order_id": order_id, "order_amount": 230}, "payment": {"payment_status": "SUCCESS"}}}
        self.assertEqual(self.web.post("/api/pay/webhook", fake, format="json").status_code, 200)
        self.assertFalse(Payment.objects.exists())
        self.cf.pay(order_id)
        self.web.post("/api/pay/webhook", fake, format="json")
        self.assertEqual(OnlineOrder.objects.get(order_id=order_id).status, OnlineOrder.Status.PAID)
        self.assertEqual(self.web.post("/api/pay/webhook", {"junk": 1}, format="json").status_code, 200)

    def test_order_status_only_through_its_own_sticker(self):
        order_id = self.start().json()["order_id"]
        r = self.web.get(f"/api/pay/{self.other_sticker.code}/orders/{order_id}")
        self.assertEqual(r.status_code, 404)

    def test_reconcile_confirms_late_and_expires_old(self):
        late = self.start().json()["order_id"]
        self.cf.pay(late)
        OnlineOrder.objects.filter(order_id=late).update(created_at=timezone.now() - timedelta(minutes=5))
        done = online.reconcile()
        self.assertEqual(done["paid"], 1)
        self.assertEqual(OnlineOrder.objects.get(order_id=late).status, OnlineOrder.Status.PAID)
        # A new month's bill, an abandoned order two days old:
        cust2 = make_customer(self.org, self.cable, mobile="9123400000", name="Mani")
        get_or_create_bill(cust2, first_of_this_month())
        s2 = PaySticker.objects.get(number=self.other_sticker.number)
        online.link_sticker(user=self.owner, customer=cust2, code=s2.code)
        old = self.web.post(f"/api/pay/{s2.code}/order", {}, format="json").json()["order_id"]
        OnlineOrder.objects.filter(order_id=old).update(created_at=timezone.now() - timedelta(days=3))
        self.assertEqual(online.reconcile()["expired"], 1)
        self.assertEqual(OnlineOrder.objects.get(order_id=old).status, OnlineOrder.Status.EXPIRED)

    def test_internet_customer_pays_open_renewal_bill(self):
        net = make_customer(self.org, self.net, mobile="9123411111", name="Anbu")
        from billing.services import current_bill

        bill = current_bill(net)
        s = PaySticker.objects.get(number=self.other_sticker.number)
        online.link_sticker(user=self.owner, customer=net, code=s.code)
        body = self.web.get(f"/api/pay/{s.code}").json()
        self.assertEqual(body["state"], "due")
        self.assertEqual(Decimal(body["amount"]), bill.balance)
        self.assertEqual(body["service"], "internet")

    def test_staff_cannot_save_an_online_payment(self):
        r = client_for(self.owner).post("/api/payments", {"customer_id": self.customer.id, "amount": "230",
                                                          "method": "online"}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertFalse(Payment.objects.exists())

    def test_order_throttled_per_ip(self):
        codes = [self.start().status_code for _ in range(22)]
        self.assertIn(429, codes)


@override_settings(**PARTNER)
class StickerTests(TestCase):
    def setUp(self):
        cache.clear()
        self.org = make_org("ST1", online_pay_enabled=True, cashfree_merchant_id="M1")
        self.org2 = make_org("ST2")
        cable, _ = make_plans(self.org)
        cable2, _ = make_plans(self.org2)
        self.c1 = make_customer(self.org, cable, mobile="9000000001", name="A One")
        self.c2 = make_customer(self.org, cable, mobile="9000000002", name="B Two")
        self.x1 = make_customer(self.org2, cable2, mobile="9000000003", name="X Other")
        self.owner = make_user("st_owner", Roles.OWNER, self.org)
        self.agent = make_user("st_agent", Roles.AGENT, self.org)
        self.owner2 = make_user("st_owner2", Roles.OWNER, self.org2)
        self.admin = make_user("st_admin", Roles.PLATFORM_ADMIN)
        first, _ = online.create_batch(5)
        self.s = list(PaySticker.objects.order_by("number"))

    def link(self, user, customer, code):
        return client_for(user).post(f"/api/contacts/{customer.id}/sticker", {"code": code}, format="json")

    def test_agent_links_by_scanned_url_or_typed_code(self):
        r = self.link(self.agent, self.c1, f"https://lcodesk.in/p/{self.s[0].code}")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["sticker_number"], self.s[0].number)
        r = self.link(self.agent, self.c2, f"  {self.s[1].code.upper()} ")
        self.assertEqual(r.status_code, 200, r.content)
        row = client_for(self.owner).get(f"/api/contacts/{self.c1.id}").json()
        self.assertEqual(row["sticker_number"], self.s[0].number)
        listed = client_for(self.owner).get("/api/contacts").json()
        listed = listed["results"] if isinstance(listed, dict) else listed
        self.assertEqual({r["id"]: r["sticker_number"] for r in listed}[self.c2.id], self.s[1].number)

    def test_number_alone_does_not_link(self):
        r = self.link(self.agent, self.c1, str(self.s[0].number))
        self.assertEqual(r.status_code, 400)

    def test_one_sticker_per_connection_and_per_operator(self):
        self.assertEqual(self.link(self.agent, self.c1, self.s[0].code).status_code, 200)
        self.assertEqual(self.link(self.agent, self.c1, self.s[1].code).status_code, 400)  # already has one
        self.assertEqual(self.link(self.agent, self.c2, self.s[0].code).status_code, 400)  # on another customer
        self.assertEqual(self.link(self.owner2, self.x1, self.s[0].code).status_code, 400)  # other operator's
        # Other operator can't even reach this customer.
        self.assertEqual(self.link(self.owner2, self.c1, self.s[2].code).status_code, 404)

    def test_unlink_and_void(self):
        self.link(self.agent, self.c1, self.s[0].code)
        api = f"/api/contacts/{self.c1.id}/sticker"
        self.assertEqual(client_for(self.agent).delete(api).status_code, 403)
        self.assertEqual(client_for(self.owner).delete(api).status_code, 200)
        # Freed: still this operator's, can go on another of its customers.
        self.assertEqual(self.link(self.agent, self.c2, self.s[0].code).status_code, 200)
        self.assertEqual(client_for(self.owner).delete(f"/api/contacts/{self.c2.id}/sticker?void=1").status_code, 200)
        self.assertEqual(APIClient().get(f"/api/pay/{self.s[0].code}").status_code, 404)  # QR stops working
        self.assertEqual(self.link(self.agent, self.c2, self.s[0].code).status_code, 400)

    def test_platform_admin_makes_and_lists_batches(self):
        api = client_for(self.admin)
        r = api.post("/api/stickers/batch", {"count": 10, "label": "Roll 2"}, format="json")
        self.assertEqual(r.status_code, 201)
        self.assertEqual(r.json(), {"first": 6, "last": 15})
        rows = api.get("/api/stickers?start=6&end=15").json()
        self.assertEqual(len(rows["results"]), 10)
        self.assertEqual(rows["last_number"], 15)
        self.assertEqual(len({x["code"] for x in rows["results"]}), 10)
        self.assertEqual(api.post("/api/stickers/batch", {"count": 0}, format="json").status_code, 400)
        self.assertEqual(client_for(self.owner).post("/api/stickers/batch", {"count": 5}, format="json").status_code, 403)
        self.assertEqual(client_for(self.owner).get("/api/stickers").status_code, 403)

    def test_operator_cannot_switch_on_online_pay_himself(self):
        r = client_for(self.owner2).patch(f"/api/organizations/{self.org2.id}", {"online_pay_enabled": True,
                                                                    "cashfree_merchant_id": "HACK"}, format="json")
        self.org2.refresh_from_db()
        self.assertFalse(self.org2.online_pay_enabled)
        self.assertEqual(self.org2.cashfree_merchant_id, "")
        self.assertEqual(r.status_code, 200)  # accepted, but those two fields are read-only for owners

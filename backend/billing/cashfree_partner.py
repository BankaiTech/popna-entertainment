"""
Cashfree as a PARTNER (Embedded Payments): customers pay their operator, the money settles to the operator's bank.

Same Orders / Refunds API as orgs/cashfree.py (operators paying LCO Desk), but authenticated with
  x-partner-apikey      one key for LCO Desk (server .env: CASHFREE_PARTNER_API_KEY)
  x-partner-merchantid  the operator's merchant ID (Organization.cashfree_merchant_id)
instead of x-client-id / x-client-secret. Nothing here trusts the browser or a webhook body: a payment is
real only when get_order() says PAID for the exact amount (billing/online.py).
"""
import logging
import uuid
from datetime import timedelta
from decimal import Decimal

import requests
from django.conf import settings
from django.utils import timezone

log = logging.getLogger(__name__)
TIMEOUT = 20
ORDER_EXPIRY = timedelta(minutes=30)  # a checkout left open longer than this can no longer be paid


class PartnerError(Exception):
    pass


ORDER_EXPIRY = timedelta(minutes=30)  # a checkout left open longer than this can no longer be paid


def configured():
    return bool(settings.CASHFREE_PARTNER_API_KEY)


def mode():
    """For the browser checkout SDK: which Cashfree it should open."""
    return "production" if settings.CASHFREE_PARTNER_ENV == "production" else "sandbox"


def _base_url():
    if settings.CASHFREE_PARTNER_BASE_URL:
        return settings.CASHFREE_PARTNER_BASE_URL.rstrip("/")
    return "https://api.cashfree.com/pg" if mode() == "production" else "https://sandbox.cashfree.com/pg"


def _headers(merchant_id):
    return {
        "x-partner-apikey": settings.CASHFREE_PARTNER_API_KEY,
        "x-partner-merchantid": merchant_id,
        "x-api-version": settings.CASHFREE_API_VERSION,
        "Content-Type": "application/json",
        "Accept": "application/json",
    }


def _call(method, path, merchant_id, **kw):
    if not configured():
        raise PartnerError("Online payment is not set up.")
    try:
        resp = requests.request(method, f"{_base_url()}{path}", headers={**_headers(merchant_id), **kw.pop("extra", {})},
                                timeout=TIMEOUT, **kw)
    except requests.RequestException as exc:
        raise PartnerError(f"Could not reach Cashfree ({exc.__class__.__name__})") from exc
    try:
        data = resp.json() if resp.content else {}
    except ValueError:
        data = {}
    if resp.status_code >= 300:
        # Cashfree's message only; never our headers (they hold the partner key).
        log.warning("Cashfree partner %s %s -> %s %s", method, path.split("?")[0], resp.status_code, data.get("code"))
        raise PartnerError(data.get("message") or f"Cashfree error {resp.status_code}")
    return data


def create_order(*, merchant_id, order_id, amount, customer_ref, customer_name, phone, return_url, note):
    digits = "".join(ch for ch in (phone or "") if ch.isdigit())[-10:]
    if len(digits) != 10:
        raise PartnerError("No phone number for this payment.")
    body = {
        "order_id": order_id,
        "order_amount": float(amount),
        "order_currency": "INR",
        "customer_details": {
            "customer_id": customer_ref,
            "customer_name": (customer_name or "Customer")[:100],
            "customer_phone": digits,
        },
        "order_meta": {"return_url": return_url, "notify_url": settings.PAY_NOTIFY_URL},
        "order_note": note[:200],
        # Cashfree stops taking money for this order after this time (we keep checking it for 2 days).
        "order_expiry_time": (timezone.now() + ORDER_EXPIRY).isoformat(timespec="seconds"),
    }
    data = _call("POST", "/orders", merchant_id, json=body, extra={"x-idempotency-key": str(uuid.uuid4())})
    if not data.get("payment_session_id"):
        raise PartnerError("Cashfree did not return a payment session.")
    return data


def get_refund(merchant_id, order_id, refund_id):
    return _call("GET", f"/orders/{order_id}/refunds/{refund_id}", merchant_id)


def get_order(merchant_id, order_id):
    return _call("GET", f"/orders/{order_id}", merchant_id)


def refund(merchant_id, order_id, *, refund_id, amount, note):
    return _call("POST", f"/orders/{order_id}/refunds", merchant_id, json={
        "refund_amount": float(amount), "refund_id": refund_id, "refund_note": note[:100],
    })


def is_paid(order, expected_amount):
    """PAID and exactly the amount we asked for."""
    try:
        amount_ok = Decimal(str(order.get("order_amount"))).quantize(Decimal("0.01")) == Decimal(expected_amount)
    except Exception:  # noqa: BLE001 - bad data from outside means "not paid"
        return False
    return order.get("order_status") == "PAID" and amount_ok

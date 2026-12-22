"""
Online payment by QR sticker.

Public (no login, rate limited per IP), at /api/pay/...:
  GET  <code>                  what the pay page shows (billing/online.py pay_info)
  POST <code>/order            start a Cashfree checkout for the full amount due
  GET  <code>/orders/<id>      after Cashfree sends the phone back: confirm with Cashfree, show the receipt
  POST webhook                 Cashfree's "something happened" call. Only a nudge: we look the order up and ask
                               Cashfree ourselves, so a fake call can't mark anything paid.
Platform admin: /api/stickers (list + print), /api/stickers/batch (make blank stickers).
Staff: link / remove a sticker on a connection is an action on /api/contacts/<id>/sticker (customers/views.py).
"""
import logging

from django.http import Http404
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.decorators import api_view, authentication_classes, permission_classes, throttle_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import SimpleRateThrottle

from core.permissions import Roles, role_in

from . import cashfree_partner as cf
from . import online
from .models import OnlineOrder, PaySticker

log = logging.getLogger(__name__)


class _IPThrottle(SimpleRateThrottle):
    def get_cache_key(self, request, view):
        return self.cache_format % {"scope": self.scope, "ident": self.get_ident(request)}


class PageThrottle(_IPThrottle):
    scope = "pay_page"


class OrderThrottle(_IPThrottle):
    scope = "pay_order"


class CustomerLink:
    """A customer's personal pay link (lcodesk.in/p/<pay_code>, sent on WhatsApp): works like a sticker."""

    number = None

    def __init__(self, customer):
        self.customer, self.customer_id, self.code = customer, customer.id, customer.pay_code


def _sticker(code):
    """The QR sticker with this code, else a customer's personal pay link."""
    from customers.models import Customer

    code = online.parse_code(code)
    sticker = (PaySticker.objects.select_related("customer__organization").filter(code=code, is_void=False).first()
               if code else None)
    if sticker is not None:
        return sticker
    customer = (Customer.objects.select_related("organization", "plan").filter(pay_code=code).first()
                if code else None)
    if customer is None:
        raise Http404
    return CustomerLink(customer)


def _packs_param(request):
    keys = request.data.get("packs") if isinstance(request.data, dict) else None
    if keys is None:
        return None
    if not isinstance(keys, list) or not all(isinstance(k, str) for k in keys):
        return []
    return keys[:10]


def _order_view(order):
    data = {"order_id": order.order_id, "status": order.status, "amount": str(order.amount)}
    if order.status == OnlineOrder.Status.PAID and order.payment_id:
        p = order.payment
        data.update(receipt_no=p.receipt_no, verify_code=p.verify_code, paid_at=order.paid_at,
                    balance_after=str(p.balance_after if p.balance_after is not None else ""))
    return data


@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
@throttle_classes([PageThrottle])
def pay_page(request, code):
    return Response(online.pay_info(_sticker(code)))


@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
@throttle_classes([OrderThrottle])
def pay_order(request, code):
    try:
        order, session_id = online.start_order(_sticker(code), keys=_packs_param(request))
    except online.NotPayable as exc:
        return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
    return Response({"order_id": order.order_id, "payment_session_id": session_id, "amount": str(order.amount),
                     "mode": cf.mode()}, status=status.HTTP_201_CREATED)


@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
@throttle_classes([PageThrottle])
def pay_order_status(request, code, order_id):
    payer = _sticker(code)
    mine = ({"sticker": payer} if isinstance(payer, PaySticker)
            else {"customer": payer.customer, "sticker__isnull": True})
    order = get_object_or_404(OnlineOrder.objects.select_related("payment"), order_id=order_id[:45], **mine)
    try:
        order = online.confirm(order)
    except cf.PartnerError:
        pass  # Cashfree slow: show "checking", the page asks again and the scheduler checks too
    order.refresh_from_db()
    return Response(_order_view(order))


@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
@throttle_classes([PageThrottle])
def pay_webhook(request):
    data = request.data if isinstance(request.data, dict) else {}
    order_id = str(((data.get("data") or {}).get("order") or {}).get("order_id", ""))[:45]
    order = OnlineOrder.objects.filter(order_id=order_id).first() if order_id.startswith("lcp-") else None
    if order is not None:
        try:
            online.confirm(order)
        except cf.PartnerError:
            return Response({"detail": "retry"}, status=status.HTTP_503_SERVICE_UNAVAILABLE)  # Cashfree retries
    return Response({"ok": True})


# ── Platform admin: blank sticker rolls ────────────────────────────────────────────────────────────────────

@api_view(["GET"])
@permission_classes([role_in(Roles.PLATFORM_ADMIN)])
def sticker_list(request):
    """?start=&end= (numbers, at most 2000): for printing, with the QR code values."""
    try:
        start = int(request.query_params.get("start", 1))
        end = int(request.query_params.get("end", start + 99))
    except ValueError:
        return Response({"detail": "start and end must be numbers."}, status=status.HTTP_400_BAD_REQUEST)
    if end < start or end - start >= 2000:
        return Response({"detail": "Choose up to 2000 stickers."}, status=status.HTTP_400_BAD_REQUEST)
    rows = (PaySticker.objects.filter(number__gte=start, number__lte=end).select_related("organization")
            .order_by("number"))
    from django.db.models import Max

    return Response({
        "last_number": PaySticker.objects.aggregate(m=Max("number"))["m"] or 0,
        "results": [{"number": s.number, "code": s.code, "batch": s.batch, "is_void": s.is_void,
                     "operator": s.organization.name if s.organization_id else None,
                     "linked": s.customer_id is not None} for s in rows],
    })


@api_view(["POST"])
@permission_classes([role_in(Roles.PLATFORM_ADMIN)])
def sticker_batch(request):
    try:
        count = int(request.data.get("count", 0))
    except (TypeError, ValueError):
        count = 0
    first, last = online.create_batch(count, str(request.data.get("label", "")))
    return Response({"first": first, "last": last}, status=status.HTTP_201_CREATED)


# ── Owner / manager: online payments that need a look ──────────────────────────────────────────────────────

@api_view(["GET"])
@permission_classes([role_in(*Roles.OFFICE)])
def online_orders(request):
    """Last 30 days of customer online payments that did NOT become a normal receipt: refunded (paid twice)
    or refund still starting. Paid ones are in the Receipts tab like any other payment."""
    from datetime import timedelta

    from django.utils import timezone

    from core.mixins import require_org

    org = require_org(request.user)
    rows = (OnlineOrder.objects.filter(organization=org, created_at__gte=timezone.now() - timedelta(days=30),
                                       status__in=[OnlineOrder.Status.REFUND_PENDING, OnlineOrder.Status.REFUNDED])
            .select_related("customer").order_by("-created_at")[:100])
    return Response([{"order_id": o.order_id, "customer_id": o.customer_id, "customer_name": o.customer.name,
                      "amount": str(o.amount), "status": o.status, "paid_at": o.paid_at, "note": o.note}
                     for o in rows])


# ── Owner / manager: their own sticker rolls ───────────────────────────────────────────────────────────────
# Stickers made here belong to the operator from the start (no other operator's agent can link them). The
# superadmin's "Use QR pay stickers" switch must be on: stickers are useless without online payments.

def _sticker_org(request):
    from rest_framework.exceptions import PermissionDenied

    from core.mixins import require_org

    org = require_org(request.user)
    if not org.online_pay_enabled:
        raise PermissionDenied("QR pay stickers are not switched on for your account. Contact LCO Desk.")
    return org


@api_view(["GET"])
@permission_classes([role_in(*Roles.OFFICE)])
def my_sticker_batches(request):
    """This operator's stickers as ranges of consecutive numbers (one per printed batch), newest first."""
    org = _sticker_org(request)
    rows = (PaySticker.objects.filter(organization=org).order_by("number")
            .values_list("number", "batch", "made_by_id", "customer_id", "is_void", "created_at"))
    ranges = []
    for number, batch, made_by, customer_id, is_void, created in rows:
        own = made_by is not None
        cur = ranges[-1] if ranges else None
        if cur and number == cur["last"] + 1 and batch == cur["note"] and own == cur["made_here"]:
            cur["last"] = number
        else:
            cur = {"first": number, "last": number, "note": batch, "made_here": own, "made_at": created,
                   "count": 0, "on_box": 0, "void": 0}
            ranges.append(cur)
        cur["count"] += 1
        cur["on_box"] += customer_id is not None and not is_void
        cur["void"] += bool(is_void)
    ranges.reverse()
    blank = PaySticker.objects.filter(organization=org, customer__isnull=True, is_void=False).count()
    return Response({"batches": ranges[:200], "unused": blank,
                     "batch_max": online.OWNER_BATCH_MAX, "unused_max": online.OWNER_BLANK_MAX})


@api_view(["GET"])
@permission_classes([role_in(*Roles.OFFICE)])
def my_stickers(request):
    """?start=&end= (at most 500 numbers): this operator's stickers in that range, for printing.
    Other operators' and unassigned numbers are simply not returned."""
    org = _sticker_org(request)
    try:
        start = int(request.query_params.get("start", 1))
        end = int(request.query_params.get("end", start))
    except ValueError:
        return Response({"detail": "start and end must be numbers."}, status=status.HTTP_400_BAD_REQUEST)
    if end < start or end - start >= online.OWNER_BATCH_MAX:
        return Response({"detail": "Choose up to 500 stickers."}, status=status.HTTP_400_BAD_REQUEST)
    rows = (PaySticker.objects.filter(organization=org, number__gte=start, number__lte=end)
            .select_related("customer").order_by("number"))
    return Response({"operator": org.name,
                     "results": [{"number": s.number, "code": s.code, "batch": s.batch, "is_void": s.is_void,
                                  "linked": s.customer_id is not None,
                                  "customer_name": s.customer.name if s.customer_id else None} for s in rows]})


@api_view(["POST"])
@permission_classes([role_in(*Roles.OFFICE)])
def my_sticker_batch(request):
    org = _sticker_org(request)
    try:
        count = int(request.data.get("count", 0))
    except (TypeError, ValueError):
        count = 0
    first, last = online.create_batch(count, str(request.data.get("note", "")), organization=org, user=request.user)
    return Response({"first": first, "last": last}, status=status.HTTP_201_CREATED)

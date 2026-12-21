"""
Customers pay their operator online by scanning the QR sticker on their box (lcodesk.in/p/<code>).

  pay_info(sticker)    what the public page may show: operator, masked name, last 4 of the box, amount due
  start_order(sticker) a Cashfree order (partner, operator's merchant ID) for the FULL balance of the due bill
  confirm(order)       asks Cashfree; PAID for exactly that amount -> a normal Payment (receipt no., SMS receipt)
                       If the bill was paid meanwhile (cash the same day) the money is refunded automatically.
  reconcile()          scheduler, every 5 min: orders whose return page / webhook never reached us

The amount is always worked out here, never taken from the browser. Only the open bill the collect screen
would use is payable (cable: this month's bill; internet: the open renewal bill), and only in full.
"""
import logging
import secrets
from datetime import timedelta

from django.conf import settings
from django.db import connection, transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from core.audit import audit

from . import cashfree_partner as cf
from .models import Bill, OnlineOrder, Payment, PaySticker
from .services import month_start, record_payment

log = logging.getLogger(__name__)

CONFIRM_AFTER = timedelta(minutes=2)   # reconcile: give the return page / webhook a head start
GIVE_UP_AFTER = timedelta(days=2)      # Cashfree orders expire long before this
MAX_OPEN_ORDERS_PER_BILL = 10          # per hour: someone tapping "Pay" again and again


class NotPayable(Exception):
    """Shown to the customer as a plain message."""


# ── What the public page shows ─────────────────────────────────────────────────────────────────────────────

def masked_name(name):
    """'Ravi Kumar' -> 'R*** K'. Enough for the customer to recognise, too little for anyone else."""
    parts = [p for p in (name or "").split() if p]
    if not parts:
        return ""
    first = parts[0][0].upper() + "***"
    return f"{first} {parts[-1][0].upper()}" if len(parts) > 1 else first


def last4(value):
    value = (value or "").strip()
    return value[-4:] if len(value) > 4 else value


def due_bill(customer, today=None):
    """The bill an online payment goes against, or None. Read-only: never creates a bill."""
    today = today or timezone.localdate()
    open_bills = Bill.objects.filter(customer=customer, status__in=[Bill.Status.UNPAID, Bill.Status.PARTIAL])
    if customer.is_cable:
        bill = open_bills.filter(period=month_start(today)).first()
    else:
        bill = open_bills.order_by("-period").first()
    if bill is None or bill.balance <= 0:
        return None
    return bill


def operator_ready(org):
    return bool(org.online_pay_enabled and org.cashfree_merchant_id and cf.configured()
                and org.status == org.Status.ACTIVE)


def pay_info(sticker):
    """Everything the public page needs, as a dict with a 'state'."""
    if sticker.customer_id is None:
        return {"state": "unlinked", "number": sticker.number}
    customer = sticker.customer
    org = customer.organization
    base = {
        "number": sticker.number,
        "operator": org.name,
        "operator_phone": org.contact_phone or org.owner_mobile or "",
        "customer": masked_name(customer.name),
        "box_last4": last4(customer.stb_number or customer.box_number),
        "service": "cable" if customer.is_cable else "internet",
    }
    return {**base, **quote(customer)}


# ── Paying ─────────────────────────────────────────────────────────────────────────────────────────────────

def _order_id(org):
    return f"lcp-{org.id}-{secrets.token_hex(8)}"


EARLY_RENEW_DAYS = 15   # internet: may renew online this many days before expiry (not months ahead by mistake)


def online_state(customer, today=None):
    """(state, bill) for paying online: unavailable | nothing_due | due | renew.
    renew = internet with no open bill yet, inside the early-renewal window: the bill is made when they pay."""
    today = today or timezone.localdate()
    org = customer.organization
    if not operator_ready(org) or customer.status != customer.Status.ACTIVE:
        return "unavailable", None
    bill = due_bill(customer, today)
    if bill is not None:
        return "due", bill
    if not customer.is_cable and customer.monthly_amount() > 0 and (
            customer.valid_until is None or (customer.valid_until - today).days <= EARLY_RENEW_DAYS):
        return "renew", None
    return "nothing_due", None


def quote(customer, today=None):
    """What paying online now would be: {'state': ...} plus amount and dates when payable.
    Internet also gets valid_until (now) and renews_to (after paying), same rule as a cash renewal."""
    today = today or timezone.localdate()
    state, bill = online_state(customer, today)
    if state not in ("due", "renew"):
        return {"state": state}
    if bill is not None:
        amount, period, due = bill.balance, bill.period, bill.due_date
    else:
        amount = customer.monthly_amount()
        period = customer.valid_until if customer.valid_until and customer.valid_until >= today else today
        due = period
    out = {"state": "due", "amount": str(amount), "period": period.isoformat(), "due_date": due.isoformat(),
           "mode": cf.mode()}
    if not customer.is_cable:
        out["valid_until"] = customer.valid_until.isoformat() if customer.valid_until else None
        out["renews_to"] = (max(period, today) + timedelta(days=customer.validity_days())).isoformat()
    return out


def start_order(sticker):
    """Sticker page: Cashfree order for the full balance. Returns (OnlineOrder, payment_session_id)."""
    if sticker.customer_id is None:
        raise NotPayable("This sticker is not linked to a connection yet.")
    return _start(sticker.customer, sticker=sticker,
                  return_url=lambda oid: f"{settings.PAY_PAGE_BASE_URL.rstrip('/')}/{sticker.code}?order_id={oid}")


def start_customer_order(customer):
    """Customer app (logged in): same order, back to the customer's home screen afterwards."""
    return _start(customer, sticker=None,
                  return_url=lambda oid: f"{settings.CUSTOMER_PAY_RETURN_URL}?order_id={oid}")


def _start(customer, *, sticker, return_url):
    org = customer.organization
    state, bill = online_state(customer)
    if state == "unavailable":
        raise NotPayable("Online payment is not available. Please pay your operator.")
    if state == "renew":
        # Internet renewing early: the renewal bill the daily job would make anyway (starts at expiry).
        from .services import current_bill
        bill = current_bill(customer)
    if bill is None or bill.balance <= 0:
        raise NotPayable("Nothing is due right now.")
    recent = OnlineOrder.objects.filter(bill=bill, created_at__gte=timezone.now() - timedelta(hours=1)).count()
    if recent >= MAX_OPEN_ORDERS_PER_BILL:
        raise NotPayable("Too many tries. Please wait a while and try again.")

    order = OnlineOrder.objects.create(
        organization=org, order_id=_order_id(org), customer=customer, bill=bill, sticker=sticker,
        amount=bill.balance, merchant_id=org.cashfree_merchant_id,
    )
    try:
        data = cf.create_order(
            merchant_id=order.merchant_id, order_id=order.order_id, amount=order.amount,
            customer_ref=f"c{customer.id}", customer_name=customer.name,
            phone=customer.mobile or org.contact_phone or org.owner_mobile,
            return_url=return_url(order.order_id),
            note=f"{org.name} - {bill.period:%b %Y}",
        )
    except cf.PartnerError as exc:
        order.status = OnlineOrder.Status.EXPIRED
        order.note = f"Could not start: {exc}"[:300]
        order.save(update_fields=["status", "note", "updated_at"])
        raise NotPayable("Could not start the payment. Please try again in a minute.") from exc
    return order, data["payment_session_id"]


def confirm(order):
    """Ask Cashfree. Safe to call many times at once (return page, webhook, scheduler): the row is locked."""
    if order.status == OnlineOrder.Status.REFUND_PENDING:
        return _start_refund(order)
    if order.status != OnlineOrder.Status.CREATED:
        return order
    data = cf.get_order(order.merchant_id, order.order_id)  # outside the lock: a slow Cashfree holds nothing
    with transaction.atomic():
        order = OnlineOrder.objects.select_for_update().get(pk=order.pk)
        if order.status != OnlineOrder.Status.CREATED:
            return order
        if cf.is_paid(data, order.amount):
            return _record(order)
        if data.get("order_status") in ("EXPIRED", "TERMINATED"):
            order.status = OnlineOrder.Status.EXPIRED
            order.save(update_fields=["status", "updated_at"])
    return order


def _record(order):
    """Inside confirm()'s transaction, order row locked. PAID at Cashfree -> Payment, or refund if not due."""
    order.paid_at = timezone.now()
    try:
        with transaction.atomic():  # savepoint: a refused payment must not undo the order update below
            payment = record_payment(user=None, customer=order.customer, amount=order.amount,
                                     method=Payment.Method.ONLINE, bill=order.bill, note=f"Online {order.order_id}")
    except ValidationError as exc:
        # Most often: staff collected cash for this bill after the customer opened the pay page.
        order.status = OnlineOrder.Status.REFUND_PENDING
        order.note = f"Not due any more ({_first_error(exc)}). Refunding."[:300]
        order.save(update_fields=["status", "paid_at", "note", "updated_at"])
        audit(None, "online_payment_refund", order, order_id=order.order_id, amount=order.amount)
        transaction.on_commit(lambda: _start_refund(OnlineOrder.objects.get(pk=order.pk)))
        return order
    order.status = OnlineOrder.Status.PAID
    order.payment = payment
    order.save(update_fields=["status", "payment", "paid_at", "updated_at"])
    return order


def _first_error(exc):
    detail = exc.detail
    if isinstance(detail, dict):
        detail = next(iter(detail.values()), "")
    if isinstance(detail, list):
        detail = detail[0] if detail else ""
    return str(detail)


def _start_refund(order):
    """Ask Cashfree to refund an order we could not use. Retried by reconcile() until Cashfree accepts."""
    if order.status != OnlineOrder.Status.REFUND_PENDING:
        return order
    refund_id = order.refund_id or f"rf-{order.order_id}"[:40]
    try:
        cf.refund(order.merchant_id, order.order_id, refund_id=refund_id, amount=order.amount,
                  note="Bill already paid")
    except cf.PartnerError as exc:
        if "already" not in str(exc).lower():  # a refund with this id exists = done before
            log.warning("online refund %s not started yet: %s", order.order_id, exc)
            OnlineOrder.objects.filter(pk=order.pk).update(refund_id=refund_id)
            order.refresh_from_db()
            return order
    OnlineOrder.objects.filter(pk=order.pk, status=OnlineOrder.Status.REFUND_PENDING).update(
        status=OnlineOrder.Status.REFUNDED, refund_id=refund_id, updated_at=timezone.now())
    order.refresh_from_db()
    return order


def reconcile(now=None, limit=50):
    """Scheduler: confirm orders we never heard back on, retry refunds, close old ones."""
    now = now or timezone.now()
    done = {"checked": 0, "paid": 0, "refunded": 0, "expired": 0}
    old = OnlineOrder.objects.filter(status=OnlineOrder.Status.CREATED, created_at__lt=now - GIVE_UP_AFTER)
    for order in old[:limit]:
        try:
            order = confirm(order)  # one last look before giving up
        except cf.PartnerError:
            pass
        if order.status == OnlineOrder.Status.CREATED:
            OnlineOrder.objects.filter(pk=order.pk, status=OnlineOrder.Status.CREATED).update(
                status=OnlineOrder.Status.EXPIRED, note="No answer from Cashfree", updated_at=now)
            done["expired"] += 1
    todo = OnlineOrder.objects.filter(
        status__in=[OnlineOrder.Status.CREATED, OnlineOrder.Status.REFUND_PENDING],
        created_at__lt=now - CONFIRM_AFTER, created_at__gte=now - GIVE_UP_AFTER,
    ).order_by("created_at")[:limit]
    for order in todo:
        done["checked"] += 1
        try:
            order = confirm(order)
        except cf.PartnerError as exc:
            log.warning("online order %s not checked: %s", order.order_id, exc)
            continue
        if order.status == OnlineOrder.Status.PAID:
            done["paid"] += 1
        elif order.status == OnlineOrder.Status.REFUNDED:
            done["refunded"] += 1
    return done


# ── Stickers (staff) ───────────────────────────────────────────────────────────────────────────────────────

def parse_code(value):
    """The scanned QR (full URL) or the code typed from the label."""
    value = (value or "").strip().lower().rstrip("/")
    if "/p/" in value:
        value = value.split("/p/", 1)[1]
    return value.split("?", 1)[0].split("#", 1)[0][:16]


@transaction.atomic
def link_sticker(*, user, customer, code):
    org = customer.organization
    sticker = PaySticker.objects.select_for_update().filter(code=parse_code(code), is_void=False).first()
    if sticker is None:
        raise ValidationError({"code": "Sticker not found. Scan the QR again or type the code printed under it."})
    if sticker.organization_id not in (None, org.id):
        raise ValidationError({"code": "This sticker belongs to another operator."})
    if sticker.customer_id == customer.id:
        return sticker
    if sticker.customer_id is not None:
        raise ValidationError({"code": f"Sticker {sticker.number:05d} is already on another connection. "
                                       "Remove it there first."})
    current = PaySticker.objects.select_for_update().filter(customer=customer, is_void=False).first()
    if current is not None:
        raise ValidationError({"code": f"This connection already has sticker {current.number:05d}. Remove it first."})
    sticker.organization = org
    sticker.customer = customer
    sticker.linked_by = user
    sticker.linked_at = timezone.now()
    sticker.save(update_fields=["organization", "customer", "linked_by", "linked_at"])
    audit(user, "sticker_linked", customer, sticker=sticker.number)
    return sticker


@transaction.atomic
def unlink_sticker(*, user, customer, void=False):
    """Take the sticker off this connection. void=True: lost / damaged, its QR stops working for good."""
    sticker = PaySticker.objects.select_for_update().filter(customer=customer, is_void=False).first()
    if sticker is None:
        raise ValidationError({"detail": "This connection has no sticker."})
    sticker.customer = None
    sticker.is_void = bool(void)
    sticker.save(update_fields=["customer", "is_void"])
    audit(user, "sticker_voided" if void else "sticker_unlinked", customer, sticker=sticker.number)
    return sticker


STICKER_NUMBER_LOCK = 734_001          # pg advisory lock id: one batch takes the next numbers at a time
OWNER_BATCH_MAX = 500                  # an operator makes at most this many in one go
OWNER_BLANK_MAX = 1000                 # ... and keeps at most this many unused (not on a box) at once


@transaction.atomic
def create_batch(count, label="", *, organization=None, user=None):
    """Next `count` sticker numbers, blank, ready to print.
    Platform admin: no organization (any operator's agent can link them; the first link decides the owner).
    Owner / manager: organization set, so only that operator's agents can ever link them."""
    limit = OWNER_BATCH_MAX if organization is not None else 2000
    if not 1 <= count <= limit:
        raise ValidationError({"count": f"Make 1 to {limit} stickers at a time."})
    if organization is not None:
        blank = PaySticker.objects.filter(organization=organization, customer__isnull=True, is_void=False).count()
        if blank + count > OWNER_BLANK_MAX:
            raise ValidationError({"count": f"You already have {blank} unused stickers. Use those first "
                                            f"(at most {OWNER_BLANK_MAX} unused at a time)."})
    # Two batches at the same moment must not take the same numbers: one waits for the other.
    if connection.vendor == "postgresql":
        with connection.cursor() as cur:
            cur.execute("SELECT pg_advisory_xact_lock(%s)", [STICKER_NUMBER_LOCK])
    last = PaySticker.objects.order_by("-number").values_list("number", flat=True).first() or 0
    stickers = [PaySticker(number=last + i + 1, batch=label[:40], organization=organization, made_by=user)
                for i in range(count)]
    PaySticker.objects.bulk_create(stickers)
    if user is not None and organization is not None:
        audit(user, "stickers_made", organization, first=last + 1, last=last + count)
    return last + 1, last + count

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
from decimal import Decimal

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
GIVE_UP_AFTER = timedelta(days=2)      # Cashfree orders expire long before this (30 min, cashfree_partner.py)
NO_ANSWER_LIMIT = timedelta(days=7)    # an order Cashfree never answered about is closed after this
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
    open_bills = Bill.objects.filter(customer=customer, addon__isnull=True, status__in=[Bill.Status.UNPAID, Bill.Status.PARTIAL])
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


from .packs import EARLY_RENEW_DAYS  # noqa: E402,F401 (re-exported)  internet: pay this many days before expiry, not months ahead


def online_state(customer, today=None):
    """(state, bill) for paying online: unavailable | nothing_due | due | renew.
    Cable: this month's bill. Internet: any pack (main plan or add-on) that can be paid now (billing/packs.py);
    renew = nothing billed yet, the bill is made when they pay."""
    from . import packs as packs_mod

    today = today or timezone.localdate()
    org = customer.organization
    if not operator_ready(org) or customer.status != customer.Status.ACTIVE:
        return "unavailable", None
    bill = due_bill(customer, today)
    if customer.is_cable:
        return ("due", bill) if bill is not None else ("nothing_due", None)
    if bill is not None:
        return "due", bill
    if any(i["payable"] for i in packs_mod.packs(customer, today)):
        return "renew", None
    return "nothing_due", None


def quote(customer, today=None):
    """What paying online now would be: {'state': ...} plus amount and dates when payable.
    Internet: 'packs' lists the main plan and add-on packs (ticked = payable now); amount = the ticked ones.
    valid_until / renews_to describe the main plan when it is one of them."""
    from . import packs as packs_mod

    today = today or timezone.localdate()
    state, bill = online_state(customer, today)
    if state not in ("due", "renew"):
        return {"state": state}
    if customer.is_cable:
        return {"state": "due", "amount": str(bill.balance), "period": bill.period.isoformat(),
                "due_date": bill.due_date.isoformat(), "mode": cf.mode()}
    items = packs_mod.packs(customer, today)
    ticked = [i for i in items if i["selected"]]
    first = ticked[0]
    out = {"state": "due", "amount": str(sum((i["amount"] for i in ticked), Decimal(0))),
           "period": (first["valid_until"] or today).isoformat(),
           "due_date": (first["valid_until"] or today).isoformat(), "mode": cf.mode(),
           "packs": packs_mod.serialize(items)}
    main = items[0]
    if main["selected"]:
        out["valid_until"] = main["valid_until"].isoformat() if main["valid_until"] else None
        out["renews_to"] = main["renews_to"].isoformat()
    return out


def start_order(sticker, keys=None):
    """Sticker page (or a customer's personal pay link): Cashfree order for the full balance of the ticked
    packs. Returns (OnlineOrder, payment_session_id)."""
    if sticker.customer_id is None:
        raise NotPayable("This sticker is not linked to a connection yet.")
    real_sticker = sticker if isinstance(sticker, PaySticker) else None
    return _start(sticker.customer, sticker=real_sticker, keys=keys,
                  return_url=lambda oid: f"{settings.PAY_PAGE_BASE_URL.rstrip('/')}/{sticker.code}?order_id={oid}")


def start_customer_order(customer, keys=None):
    """Customer app (logged in): same order, back to the customer's home screen afterwards."""
    return _start(customer, sticker=None, keys=keys,
                  return_url=lambda oid: f"{settings.CUSTOMER_PAY_RETURN_URL}?order_id={oid}")


def _start(customer, *, sticker, return_url, keys=None):
    from . import packs as packs_mod

    org = customer.organization
    state, bill = online_state(customer)
    if state == "unavailable":
        raise NotPayable("Online payment is not available. Please pay your operator.")
    if state == "nothing_due":
        raise NotPayable("Nothing is due right now.")
    if customer.is_cable:
        bills = [bill]
    else:
        try:
            bills = packs_mod.bills_for(customer, keys)
        except packs_mod.NotPayable as exc:
            raise NotPayable(str(exc)) from None
    if not bills or any(b.balance <= 0 for b in bills):
        raise NotPayable("Nothing is due right now.")
    recent = OnlineOrder.objects.filter(bill=bills[0], created_at__gte=timezone.now() - timedelta(hours=1)).count()
    if recent >= MAX_OPEN_ORDERS_PER_BILL:
        raise NotPayable("Too many tries. Please wait a while and try again.")

    order = OnlineOrder.objects.create(
        organization=org, order_id=_order_id(org), customer=customer, bill=bills[0], sticker=sticker,
        amount=sum((b.balance for b in bills), Decimal(0)), merchant_id=org.cashfree_merchant_id,
    )
    if len(bills) > 1:
        order.extra_bills.set(bills[1:])
    what = bills[0].period.strftime("%b %Y") if customer.is_cable else f"{len(bills)} pack(s)"
    try:
        data = cf.create_order(
            merchant_id=order.merchant_id, order_id=order.order_id, amount=order.amount,
            customer_ref=f"c{customer.id}", customer_name=customer.name,
            phone=customer.mobile or org.contact_phone or org.owner_mobile,
            return_url=return_url(order.order_id),
            note=f"{org.name} - {what}",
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
    extra = list(order.extra_bills.all())
    try:
        with transaction.atomic():  # savepoint: a refused payment must not undo the order update below
            if not extra:
                payment = record_payment(user=None, customer=order.customer, amount=order.amount,
                                         method=Payment.Method.ONLINE, bill=order.bill,
                                         note=f"Online {order.order_id}")
            else:
                # Several packs in one payment: every pack must still owe exactly what this order collected,
                # else (one was paid in cash meanwhile) the whole payment is refunded, like a single bill.
                from . import packs as packs_mod

                bills = [Bill.objects.select_for_update().get(pk=b.pk) for b in [order.bill, *extra]]
                if sum((b.balance for b in bills), Decimal(0)) != order.amount or any(b.balance <= 0 for b in bills):
                    raise ValidationError({"amount": "A pack in this payment was already paid."})
                payment = packs_mod.pay_bills_together(
                    user=None, customer=order.customer, bills=bills, method=Payment.Method.ONLINE,
                    group_ref=order.order_id, note=f"Online {order.order_id}")[0]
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
    refund_status = "PENDING"
    try:
        data = cf.refund(order.merchant_id, order.order_id, refund_id=refund_id, amount=order.amount,
                         note="Bill already paid")
        refund_status = str(data.get("refund_status") or "PENDING")[:20]
    except cf.PartnerError as exc:
        if "already" not in str(exc).lower():  # this refund id exists / already refunded = asked before
            log.warning("online refund %s not started yet: %s", order.order_id, exc)
            OnlineOrder.objects.filter(pk=order.pk).update(refund_id=refund_id)
            order.refresh_from_db()
            return order
    # REFUNDED = Cashfree accepted the refund; reconcile() keeps checking refund_status until SUCCESS.
    OnlineOrder.objects.filter(pk=order.pk, status=OnlineOrder.Status.REFUND_PENDING).update(
        status=OnlineOrder.Status.REFUNDED, refund_id=refund_id, refund_status=refund_status,
        updated_at=timezone.now())
    order.refresh_from_db()
    return order


def reconcile(now=None, limit=50):
    """Scheduler: confirm orders we never heard back on, retry refunds, close old ones."""
    now = now or timezone.now()
    done = {"checked": 0, "paid": 0, "refunded": 0, "expired": 0}
    old = OnlineOrder.objects.filter(status=OnlineOrder.Status.CREATED, created_at__lt=now - GIVE_UP_AFTER)
    for order in old.order_by("created_at")[:limit]:
        try:
            order = confirm(order)  # one last look before giving up
        except cf.PartnerError as exc:
            # Never close an order Cashfree has not answered about (it may be paid): ask again next time,
            # for up to a week.
            if order.created_at >= now - NO_ANSWER_LIMIT:
                log.warning("online order %s not checked: %s", order.order_id, exc)
                continue
            log.error("online order %s: no answer from Cashfree for a week; closing it", order.order_id)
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
    # Refunds Cashfree has not accepted yet: keep asking, however old (the customer is owed this money).
    for order in OnlineOrder.objects.filter(status=OnlineOrder.Status.REFUND_PENDING,
                                            created_at__lt=now - GIVE_UP_AFTER).order_by("updated_at")[:limit]:
        if _start_refund(order).status == OnlineOrder.Status.REFUNDED:
            done["refunded"] += 1
        elif order.created_at < now - timedelta(days=3):
            log.error("online refund %s still not accepted by Cashfree", order.order_id)  # reaches Sentry
    done["refund_checked"] = _check_refunds(now, limit)
    return done


def _check_refunds(now, limit):
    """Refunds Cashfree accepted: follow them to SUCCESS. Cancelled by Cashfree = ask again with a new id."""
    checked = 0
    todo = (OnlineOrder.objects.filter(status=OnlineOrder.Status.REFUNDED, updated_at__gte=now - timedelta(days=30))
            .exclude(refund_status="SUCCESS").exclude(refund_id="").order_by("updated_at")[:limit])
    for order in todo:
        try:
            data = cf.get_refund(order.merchant_id, order.order_id, order.refund_id)
        except cf.PartnerError as exc:
            log.warning("refund %s not checked: %s", order.refund_id, exc)
            continue
        checked += 1
        state = str(data.get("refund_status") or "")[:20]
        if state == "CANCELLED":
            tries = order.refund_id.count("-r") + 2
            log.error("refund %s cancelled by Cashfree; asking again", order.refund_id)
            OnlineOrder.objects.filter(pk=order.pk, status=OnlineOrder.Status.REFUNDED).update(
                status=OnlineOrder.Status.REFUND_PENDING, refund_status=state,
                refund_id=f"rf-{order.order_id}-r{tries}"[:40], updated_at=now)
        elif state and state != order.refund_status:
            OnlineOrder.objects.filter(pk=order.pk).update(refund_status=state)
    return checked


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

"""Cable: collect several unpaid months in one go (e.g. last month + this month).

Each month is its own bill; the amount is applied to the OLDEST ticked month first, so a short payment
clears old dues before the new month. One receipt per month, sharing one group_ref, and ONE message
(SMS / WhatsApp) to the customer with the total and the months (same as broadband packs paid together).
"""
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from .models import Bill

MAX_MONTHS = 24
OLD_DUE_MAX_YEARS = 2   # old dues (before LCO Desk) can go back this far


def first_month(customer):
    """The first month LCO Desk knows for this customer: their earliest bill, or the month they were added."""
    from .services import month_start

    added = month_start(timezone.localtime(customer.created_at).date()) if customer.created_at else None
    earliest = (Bill.objects.filter(customer=customer, addon__isnull=True).order_by("period")
                .values_list("period", flat=True).first())
    return min(d for d in (added, earliest) if d) if (added or earliest) else month_start(timezone.localdate())


def old_due_bills(*, user, customer, old_dues, today=None):
    """Old dues typed while collecting: [{period: 'YYYY-MM', amount}] -> new bills for months BEFORE the customer
    was in LCO Desk. Every one is written to the audit log (who entered it, which month, how much)."""
    from datetime import date

    from core.audit import audit

    from .services import due_date_for, month_start

    today = today or timezone.localdate()
    if not isinstance(old_dues, list) or len(old_dues) > MAX_MONTHS:
        raise ValidationError({"old_dues": "Enter at most 24 old months."})
    start = first_month(customer)
    oldest = date(today.year - OLD_DUE_MAX_YEARS, today.month, 1)
    seen, bills = set(), []
    for row in old_dues:
        try:
            y, m = (int(x) for x in str(row.get("period", ""))[:7].split("-"))
            period = date(y, m, 1)
            amount = Decimal(str(row.get("amount", ""))).quantize(Decimal("0.01"))
        except (AttributeError, ValueError, TypeError, InvalidOperation):
            raise ValidationError({"old_dues": "Choose the month and enter the amount for each old due."}) from None
        label = period.strftime("%b %Y")
        if amount <= 0:
            raise ValidationError({"old_dues": f"Enter the old due amount for {label}."})
        if amount > Decimal("100000"):
            raise ValidationError({"old_dues": f"The old due for {label} looks too big. Check the amount."})
        if period in seen:
            raise ValidationError({"old_dues": f"{label} is entered twice."})
        if period >= start:
            raise ValidationError({"old_dues": f"{label} is already in LCO Desk for this customer. "
                                               f"Old dues are only for months before {start:%b %Y}."})
        if period < oldest:
            raise ValidationError({"old_dues": f"Old dues can go back at most {OLD_DUE_MAX_YEARS} years."})
        if Bill.objects.filter(customer=customer, addon__isnull=True, period=period).exists():
            raise ValidationError({"old_dues": f"{label} is already in LCO Desk for this customer."})
        seen.add(period)
        bill = Bill.objects.create(organization_id=customer.organization_id, customer=customer, period=period,
                                   amount_due=amount, due_date=due_date_for(customer, period),
                                   status=Bill.Status.UNPAID)
        audit(user, "old_due_added", bill, customer=customer.id, customer_name=customer.name,
              period=period.isoformat(), amount=str(amount))
        bills.append(bill)
    return bills


def due_months(customer, today=None):
    """Unpaid / part-paid cable months up to this month, oldest first (this month's bill is made if needed)."""
    from .services import current_bill, month_start

    if not customer.is_cable:
        return []
    today = today or timezone.localdate()
    current_bill(customer, today)  # this month always shows, even before the monthly run made it
    newest = Bill.objects.filter(customer=customer, addon__isnull=True, period__lte=month_start(today),
                                 status__in=[Bill.Status.UNPAID, Bill.Status.PARTIAL]).order_by("-period")[:MAX_MONTHS]
    return list(newest)[::-1]


def serialize(bills, today=None):
    from .services import month_start

    this_month = month_start(today or timezone.localdate())
    return [{"bill_id": b.id, "period": b.period.isoformat(), "amount_due": str(b.amount_due),
             "paid": str(b.amount_paid), "balance": str(b.balance), "due_date": b.due_date.isoformat() if b.due_date else None,
             "current": b.period == this_month} for b in bills if b.balance > 0]


def allocate(bills, amount):
    """[(bill, part)] oldest first; later months get what is left (possibly nothing)."""
    left = amount
    plan = []
    for b in sorted(bills, key=lambda x: x.period):
        part = min(left, b.balance)
        if part > 0:
            plan.append((b, part))
        left -= part
    return plan


@transaction.atomic
def collect_months(*, user, customer, bill_ids, amount, method, note="", old_dues=None, **gps):
    from notifications.customer_whatsapp import queue_customer_whatsapp_receipt
    from notifications.services import queue_group_payment_sms

    from .packs import new_group_ref
    from .services import record_payment

    if not customer.is_cable:
        raise ValidationError({"detail": "Months are for cable connections. Broadband renews by validity."})
    ids = list(dict.fromkeys(int(i) for i in bill_ids))
    if not ids and not old_dues:
        raise ValidationError({"bill_ids": "Choose at least one month."})
    if len(ids) > MAX_MONTHS:
        raise ValidationError({"bill_ids": f"At most {MAX_MONTHS} months at a time."})
    bills = list(Bill.objects.select_for_update().filter(
        pk__in=ids, customer=customer, addon__isnull=True, status__in=[Bill.Status.UNPAID, Bill.Status.PARTIAL]))
    if len(bills) != len(ids) or any(b.balance <= 0 for b in bills):
        raise ValidationError({"bill_ids": "A month was paid or changed meanwhile. Close and open Collect again."})
    if old_dues:
        bills += old_due_bills(user=user, customer=customer, old_dues=old_dues)
    try:
        amount = Decimal(str(amount)).quantize(Decimal("0.01"))
    except (InvalidOperation, TypeError, ValueError):
        raise ValidationError({"amount": "Enter the amount collected."}) from None
    total = sum((b.balance for b in bills), Decimal(0))
    if amount <= 0:
        raise ValidationError({"amount": "Enter the amount collected."})
    if amount > total:
        raise ValidationError({"amount": f"Amount is more than the balance (Rs.{total})."})
    group_ref = new_group_ref()
    payments = [
        record_payment(user=user, customer=customer, amount=part, method=method, bill=bill, note=note,
                       group_ref=group_ref, notify=False, **gps)
        for bill, part in allocate(bills, amount)
    ]
    queue_group_payment_sms(payments)
    queue_customer_whatsapp_receipt(payments)
    return payments

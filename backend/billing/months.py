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
def collect_months(*, user, customer, bill_ids, amount, method, note="", **gps):
    from notifications.customer_whatsapp import queue_customer_whatsapp_receipt
    from notifications.services import queue_group_payment_sms

    from .packs import new_group_ref
    from .services import record_payment

    if not customer.is_cable:
        raise ValidationError({"detail": "Months are for cable connections. Broadband renews by validity."})
    ids = list(dict.fromkeys(int(i) for i in bill_ids))
    if not ids:
        raise ValidationError({"bill_ids": "Choose at least one month."})
    if len(ids) > MAX_MONTHS:
        raise ValidationError({"bill_ids": f"At most {MAX_MONTHS} months at a time."})
    bills = list(Bill.objects.select_for_update().filter(
        pk__in=ids, customer=customer, addon__isnull=True, status__in=[Bill.Status.UNPAID, Bill.Status.PARTIAL]))
    if len(bills) != len(ids) or any(b.balance <= 0 for b in bills):
        raise ValidationError({"bill_ids": "A month was paid or changed meanwhile. Close and open Collect again."})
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

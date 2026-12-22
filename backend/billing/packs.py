"""
Broadband packs: a customer's main internet plan plus OTT / IPTV add-on packs (customers.CustomerAddon), each with
its own expiry and its own renewal bills. The customer (pay page / customer app) or the agent ticks the packs to
renew; one payment pays them all (one Cashfree order, or one cash collection), each pack extending from its own
expiry. Cable customers never have packs: their flow is unchanged.

A pack can be paid when it has an open bill, or is within EARLY_RENEW_DAYS of its expiry, or has expired: never
months ahead by mistake. Payable packs are ticked by default.
"""
import secrets
from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from .models import Bill

EARLY_RENEW_DAYS = 15


class NotPayable(Exception):
    pass


def plan_label(plan):
    return f"{plan.provider} {plan.name}".strip() if plan.provider else plan.name


def _item(key, name, valid_until, open_bill, price, days, today):
    if open_bill is not None:
        amount, start = open_bill.balance, max(open_bill.period, today)
    else:
        amount, start = price, (valid_until if valid_until and valid_until >= today else today)
    payable = open_bill is not None or valid_until is None or (valid_until - today).days <= EARLY_RENEW_DAYS
    return {
        "key": key, "name": name, "valid_until": valid_until, "amount": Decimal(amount),
        "renews_to": start + timedelta(days=days), "payable": bool(payable and amount > 0),
        "selected": bool(payable and amount > 0), "expired": bool(valid_until and valid_until < today),
    }


def packs(customer, today=None):
    """Internet customer: the main plan first, then active add-on packs (soonest expiry first)."""
    from .online import due_bill

    today = today or timezone.localdate()
    items = [_item("main", plan_label(customer.plan), customer.valid_until, due_bill(customer, today),
                   customer.monthly_amount(), customer.validity_days(), today)]
    addons = sorted(customer.addons.filter(is_active=True).select_related("plan"),
                    key=lambda a: (a.valid_until is None, a.valid_until or today, a.id))  # soonest end first
    for addon in addons:
        open_bill = (Bill.objects.filter(addon=addon, status__in=[Bill.Status.UNPAID, Bill.Status.PARTIAL])
                     .order_by("-period").first())
        items.append(_item(f"addon-{addon.id}", plan_label(addon.plan), addon.valid_until, open_bill,
                           addon.price(), addon.validity_days(), today))
    return items


def serialize(items):
    return [{**i, "amount": str(i["amount"]),
             "valid_until": i["valid_until"].isoformat() if i["valid_until"] else None,
             "renews_to": i["renews_to"].isoformat()} for i in items]


def bills_for(customer, keys=None, today=None):
    """The bills to pay for the ticked packs (None = the default ticks), made now if needed."""
    from .services import addon_bill, current_bill

    today = today or timezone.localdate()
    items = {i["key"]: i for i in packs(customer, today)}
    wanted = [k for k, i in items.items() if i["selected"]] if keys is None else list(dict.fromkeys(keys))
    if not wanted:
        raise NotPayable("Choose at least one pack to pay.")
    bills = []
    for key in wanted:
        item = items.get(key)
        if item is None or not item["payable"]:
            raise NotPayable("This pack can't be paid now. Refresh the page and try again.")
        if key == "main":
            bills.append(current_bill(customer, today))
        else:
            addon = customer.addons.get(pk=int(key.split("-", 1)[1]), is_active=True)
            bills.append(addon_bill(addon, today))
    bills = [b for b in bills if b.balance > 0]
    if not bills:
        raise NotPayable("Nothing is due right now.")
    return bills


def new_group_ref():
    return f"grp-{secrets.token_hex(8)}"


@transaction.atomic
def pay_bills_together(*, user, customer, bills, method, group_ref, note="", **gps):
    """One collection for several packs: a receipt per pack sharing group_ref, ONE message for the group.
    Each bill is paid in full (no partial / discount here: use the normal collect screen for that)."""
    from notifications.customer_whatsapp import queue_customer_whatsapp_receipt
    from notifications.services import queue_group_payment_sms

    from .services import record_payment

    payments = []
    for bill in bills:
        locked = Bill.objects.select_for_update().get(pk=bill.pk)
        payments.append(record_payment(user=user, customer=customer, amount=locked.balance, method=method,
                                       bill=locked, note=note, group_ref=group_ref, notify=False, **gps))
    queue_group_payment_sms(payments)
    queue_customer_whatsapp_receipt(payments)
    return payments


def collect(*, user, customer, keys, method, latitude=None, longitude=None, accuracy=None, note=""):
    """Agent / office: cash or UPI collection for the ticked packs (needs internet; full amounts)."""
    if customer.is_cable:
        raise ValidationError({"detail": "Packs are only for broadband connections."})
    try:
        bills = bills_for(customer, keys)
    except NotPayable as exc:
        raise ValidationError({"detail": str(exc)}) from None
    return pay_bills_together(user=user, customer=customer, bills=bills, method=method,
                              group_ref=new_group_ref(), note=note,
                              latitude=latitude, longitude=longitude, accuracy=accuracy)

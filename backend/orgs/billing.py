"""
LCO Desk's own billing of operators: free SMS per month, paid SMS credits, monthly fee, UPI payments.

SMS rule: every operator gets `sms_free_per_month` free SMS each calendar month (Indian date).
After that each SMS uses one paid credit. With no free SMS and no credits left, the SMS is not sent
and is marked failed with NO_BALANCE_ERROR; the owner can retry it from the SMS Log after buying SMS.
"""
import logging
from datetime import datetime, time
from decimal import ROUND_HALF_UP, Decimal

from django.conf import settings
from django.db import transaction
from django.db.models import F
from django.utils import timezone

from . import cashfree, payu
from .models import Organization, PlatformPayment

log = logging.getLogger(__name__)

SMS_STOPPED_ERROR = "SMS sending is stopped for this account by LCO Desk. Contact LCO Desk."
NO_BALANCE_ERROR = "No SMS balance: this month's free SMS are used up. Buy SMS in Settings > Plan & SMS, then retry."
UPI_APPS = ("gpay", "phonepe", "paytm", "bhim")


def month_start(today=None):
    today = today or timezone.localdate()
    first = today.replace(day=1)
    return timezone.make_aware(datetime.combine(first, time.min))


def free_used_this_month(org_id):
    from notifications.models import SmsMessage

    return SmsMessage.objects.filter(
        organization_id=org_id, status=SmsMessage.Status.SENT, billed_as="free", sent_at__gte=month_start()
    ).count()


def reserve_sms(org_id):
    """Pick how the next SMS is paid: 'free', 'credit', or None (no balance). Credits are taken atomically."""
    from .pricing import free_sms_limit_cached

    free_limit = free_sms_limit_cached(org_id)
    if free_used_this_month(org_id) < free_limit:
        return "free"
    if Organization.objects.filter(pk=org_id, sms_credits__gt=0).update(sms_credits=F("sms_credits") - 1):
        return "credit"
    return None


def release_sms(org_id, charge):
    """The SMS was not sent after all: give a reserved credit back. (Free SMS are only counted once sent.)"""
    if charge == "credit":
        Organization.objects.filter(pk=org_id).update(sms_credits=F("sms_credits") + 1)


def money(value):
    return Decimal(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


RENEWAL_CHOICES = (1, 3, 6, 12)


def renewal_quote(org, months, count=None, plan_customers=None):
    """
    (total Rs, plan_customers) for renewing `months` months. Never from the browser.
    - Operator with a special monthly fee (set by the platform admin): fee x months, no plan.
    - Everyone else: the plan for their counted customers (orgs/pricing.py).
    Returns (None, None) when that choice is not on offer.
    """
    from .pricing import allowed_plans, counted_customers, plan_for

    if months not in RENEWAL_CHOICES:
        return None, None
    if org.monthly_fee is not None:
        return money(org.monthly_fee * months), None
    count = counted_customers(org) if count is None else count
    if plan_customers is not None:
        # A plan picked on the pricing page: only the operator's own plan or a bigger listed one.
        if plan_customers not in allowed_plans(count):
            raise PlanNotAllowed()
        count = plan_customers
    plan = plan_for(count)
    price = plan["prices"].get(months)
    return (money(price), plan["covers"]) if price is not None else (None, None)


class PlanNotAllowed(Exception):
    """The picked plan is smaller than the operator's customers (or not a listed plan)."""


def renewal_price(org, months):
    return renewal_quote(org, months)[0]


def renewal_options(org):
    """The 1 / 3 / 6 / 12 month choices with total, per month and saving against paying monthly."""
    from .pricing import counted_customers

    count = None if org.monthly_fee is not None else counted_customers(org)
    one = renewal_quote(org, 1, count)[0]
    options = []
    for months in RENEWAL_CHOICES:
        total = renewal_quote(org, months, count)[0]
        if total is None or total <= 0:
            continue
        save = money(one * months - total) if one is not None else money(0)
        options.append({
            "months": months,
            "amount": str(total),
            "per_month": str(money(total / months)),
            "save": str(max(save, money(0))),
        })
    return options


def sms_usage(org):
    from notifications.models import SmsMessage

    from .pricing import effective_free_sms

    sent = SmsMessage.objects.filter(organization=org, status=SmsMessage.Status.SENT, sent_at__gte=month_start())
    return {
        "free_limit": effective_free_sms(org),
        "free_used": sent.filter(billed_as="free").count(),
        "credits_used": sent.filter(billed_as="credit").count(),
        "credits_left": org.sms_credits,
        "blocked": SmsMessage.objects.filter(
            organization=org, status=SmsMessage.Status.FAILED, last_error=NO_BALANCE_ERROR,
            created_at__gte=month_start(),
        ).count(),
        "rate": str(money(org.sms_rate)),
    }


def sms_estimate(org):
    """
    How many SMS this operator needs in a month, from today's customers and settings
    (same rules as notifications.services.should_send_for):
      payment receipt: 1 per customer per month (cable always; internet if switched on and the customer allows SMS)
      due reminders:   1 or 2 per customer per month (number of reminder stages)
    Only active customers with a mobile number get SMS.
    """
    from customers.models import Customer, ServiceCategory

    base = Customer.objects.filter(organization=org, status=Customer.Status.ACTIVE).exclude(mobile="")
    cable = base.filter(plan__category=ServiceCategory.CABLE).count()
    # Internet SMS are switched off for now (settings.SMS_INTERNET_ENABLED): they don't count.
    internet_on = settings.SMS_INTERNET_ENABLED
    internet = base.exclude(plan__category=ServiceCategory.CABLE).filter(sms_opt_in=True).count() if internet_on else 0
    stages = 1 + (1 if org.second_reminder_days_before is not None else 0)

    receipts = cable + (internet if org.internet_payment_sms_enabled else 0)
    reminders = (cable + (internet if org.internet_reminders_enabled else 0)) * stages
    total = receipts + reminders
    from .pricing import effective_free_sms

    free = effective_free_sms(org)
    extra = max(0, total - free)
    return {
        "cable_customers": cable,
        "internet_customers": internet,
        "internet_sms_available": internet_on,
        "internet_receipts_on": internet_on and org.internet_payment_sms_enabled,
        "internet_reminders_on": internet_on and org.internet_reminders_enabled,
        "reminder_stages": stages,
        "receipts": receipts,
        "reminders": reminders,
        "total": total,
        "free": free,
        "extra": extra,
        "extra_cost": str(money(extra * org.sms_rate)),
    }


def payment_info(org):
    note_id = f"org_{org.id}"
    return {
        "payee_name": settings.PLATFORM_UPI_PAYEE_NAME,
        "upi_ids": dict(settings.PLATFORM_UPI_IDS),
        "sms_note": f"Sms payment {note_id}",
        "renewal_note": f"Renewal Payment {note_id}",
        # "Pay online" buttons: one per gateway whose keys are set on the server.
        "online": cashfree.enabled(org) or payu.enabled(org),
        "online_mode": "production" if settings.CASHFREE_ENV == "production" else "sandbox",
        "gateways": [g for g, on in (("cashfree", cashfree.enabled(org)), ("payu", payu.enabled(org))) if on],
    }


@transaction.atomic
def approve_payment(payment, by):
    from .serializers import add_months

    payment = PlatformPayment.objects.select_for_update().get(pk=payment.pk)
    if payment.status not in (PlatformPayment.Status.PENDING, PlatformPayment.Status.CREATED):
        return payment
    org = Organization.objects.select_for_update().get(pk=payment.organization_id)
    if payment.kind == PlatformPayment.Kind.SMS:
        org.sms_credits = F("sms_credits") + payment.quantity
        org.save(update_fields=["sms_credits"])
    else:
        today = timezone.localdate()
        base = org.subscription_end if org.subscription_end and org.subscription_end >= today else today
        org.subscription_end = add_months(base, payment.quantity)
        if not org.subscription_start:
            org.subscription_start = today
        fields = ["subscription_end", "subscription_start"]
        if payment.plan_customers:  # the plan this renewal was priced for sets the SMS included
            org.plan_customers = payment.plan_customers
            fields.append("plan_customers")
        first = org.awaiting_first_payment
        if first:  # a self sign-up's first plan: the account is switched on now
            org.awaiting_first_payment = False
            fields.append("awaiting_first_payment")
        org.save(update_fields=fields)
        if first:
            from .self_signup import first_payment_done

            first_payment_done(org, payment)
    payment.status = PlatformPayment.Status.APPROVED
    payment.decided_by = by
    payment.decided_at = timezone.now()
    payment.save(update_fields=["status", "decided_by", "decided_at", "updated_at"])
    return payment


def reconcile_online_payments(now=None, limit=50):
    """
    Safety net for online payments (Cashfree / PayU): money taken but our app never heard back
    (webhook lost, operator closed the browser). Every few minutes ask the gateway again about orders
    still "started". After 3 days unanswered, close them as not completed. Approving stays idempotent.
    """
    from datetime import timedelta

    from django.utils import timezone

    from . import cashfree, payu

    now = now or timezone.now()
    checked = approved = 0
    open_orders = PlatformPayment.objects.filter(
        status=PlatformPayment.Status.CREATED,
        gateway__in=[PlatformPayment.Gateway.CASHFREE, PlatformPayment.Gateway.PAYU],
        created_at__lte=now - timedelta(minutes=2),  # give the normal return / webhook a chance first
    ).order_by("created_at")[:limit]
    for payment in open_orders:
        module = payu if payment.gateway == PlatformPayment.Gateway.PAYU else cashfree
        try:
            payment = module.confirm(payment)
        except (cashfree.CashfreeError, payu.PayUError) as exc:
            # e.g. an old test-mode order the live gateway does not know: still closed after 3 days.
            log.warning("reconcile %s %s: %s", payment.gateway, payment.gateway_order_id, exc)
        checked += 1
        approved += int(payment.status == PlatformPayment.Status.APPROVED)
        if payment.status == PlatformPayment.Status.CREATED and payment.created_at < now - timedelta(days=3):
            PlatformPayment.objects.filter(pk=payment.pk, status=PlatformPayment.Status.CREATED).update(
                status=PlatformPayment.Status.REJECTED, admin_note="Online payment not completed", decided_at=now)
    return {"checked": checked, "approved": approved}

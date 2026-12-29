import logging
from decimal import Decimal
from datetime import timedelta
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from customers.models import Customer, ServiceCategory
from orgs.billing import NO_BALANCE_ERROR, SMS_STOPPED_ERROR, release_sms, reserve_sms
from orgs.models import Organization

from .gateway import get_gateway
from .models import SmsMessage
from .templates import receipt_body, reminder_body, render, template_id

log = logging.getLogger(__name__)
STALE_CLAIM = timedelta(minutes=10)
# Which DLT template each customer SMS uses (see templates.py).
TEMPLATE_KIND = {SmsMessage.Kind.PAYMENT_RECEIPT: "receipt", SmsMessage.Kind.DUE_REMINDER: "reminder"}


def customer_language(customer, org=None):
    if settings.SMS_ONLY_LANGUAGE:
        return settings.SMS_ONLY_LANGUAGE  # Tamil only for now (settings.SMS_ONLY_LANGUAGE)
    org = org or customer.organization
    return customer.sms_language or org.sms_language or "en"


def enqueue_customer_sms(*, customer, kind, body, dedupe_key, payment=None, bill=None):
    """
    The ONLY way to queue an SMS: it always goes to a customer, using the operator's approved
    English or Tamil template. Idempotent: the same dedupe_key never creates a second SMS.
    """
    if not customer.mobile:
        return None
    org = customer.organization
    lang = customer_language(customer, org)
    tpl = TEMPLATE_KIND.get(kind, "receipt")
    msg, created = SmsMessage.objects.get_or_create(
        dedupe_key=dedupe_key,
        defaults={
            "organization": org,
            "kind": kind,
            "customer": customer,
            "recipient_name": customer.name,
            "to_mobile": customer.mobile,
            "language": lang,
            "template_id": template_id(tpl, lang),
            "body": render(tpl, lang, customer.name, body(lang), org.display_name),
            "payment": payment,
            "bill": bill,
        },
    )
    return msg if created else None


def should_send_for(customer, internet_flag):
    """Cable: always (operator requirement). Internet: switched off for now (SMS_INTERNET_ENABLED);
    when on, only if the operator AND the customer allow it."""
    if customer.plan.category == ServiceCategory.CABLE:
        return True
    return bool(settings.SMS_INTERNET_ENABLED and internet_flag and customer.sms_opt_in)


def _whatsapp_instead(customer):
    """Broadband reminders go on WhatsApp instead of SMS."""
    from .customer_whatsapp import wants_whatsapp

    return wants_whatsapp(customer)


def _whatsapp_receipt_instead(customer):
    """Receipts (cable and broadband) go on WhatsApp with the PDF instead of SMS."""
    from .customer_whatsapp import wants_whatsapp_receipt

    return wants_whatsapp_receipt(customer)


def queue_payment_sms(payment, whatsapp_failed=False):
    """whatsapp_failed=True: the WhatsApp receipt could not be delivered, so send the SMS receipt after all."""
    customer = payment.customer
    org = payment.organization
    if not should_send_for(customer, org.internet_payment_sms_enabled):
        return []
    if not whatsapp_failed and _whatsapp_receipt_instead(customer):
        return []  # the WhatsApp receipt (PDF attached) goes instead: one message, one credit
    if payment.amount <= 0:
        return []  # free connection marked paid (or discount only): no "₹0 received" SMS
    msg = enqueue_customer_sms(
        customer=customer, kind=SmsMessage.Kind.PAYMENT_RECEIPT,
        body=lambda lang: receipt_body(lang, payment.amount, payment.receipt_no, payment.bill.balance,
                                       timezone.localdate(payment.collected_at)),
        dedupe_key=f"receipt:{payment.id}:customer", payment=payment,
    )
    return [msg] if msg else []


def queue_due_reminders(today=None):
    """
    For each operator: unpaid bills due within the next N days get ONE reminder per stage.
    Using a window (not an exact date) means a missed day still sends the reminder.
    """
    from billing.models import Bill

    today = today or timezone.localdate()
    created = 0
    for org in Organization.objects.filter(status=Organization.Status.ACTIVE):
        stages = sorted({org.reminder_days_before, *([org.second_reminder_days_before]
                                                      if org.second_reminder_days_before is not None else [])})
        window_end = today + timedelta(days=max(stages))
        bills = (
            Bill.objects.filter(
                organization=org,
                addon__isnull=True,  # OTT / IPTV packs: WhatsApp reminders (customer_whatsapp.py), not SMS
                status__in=[Bill.Status.UNPAID, Bill.Status.PARTIAL],
                due_date__gte=today,
                due_date__lte=window_end,
                customer__status=Customer.Status.ACTIVE,
            )
            .select_related("customer__plan", "customer__organization")
        )
        for bill in bills:
            customer = bill.customer
            if not should_send_for(customer, org.internet_reminders_enabled):
                continue
            if _whatsapp_instead(customer):
                continue  # broadband with WhatsApp on: the WhatsApp renewal reminder (with pay link) instead
            if bill.balance <= 0:
                continue  # free connection: nothing to ask the customer for
            # One SMS per reminder stage: e.g. 3 days before, then 1 day before. The smallest stage that
            # applies wins, so a late run never sends two reminders on the same day.
            days_left = (bill.due_date - today).days
            stage = min(s for s in stages if days_left <= s)
            from .customer_whatsapp import queue_cable_due, wants_whatsapp_cable_due

            if wants_whatsapp_cable_due(customer):  # SMS switched off by the superadmin: WhatsApp instead
                created += int(queue_cable_due(customer, bill, stage))
                continue
            if enqueue_customer_sms(
                customer=customer, kind=SmsMessage.Kind.DUE_REMINDER,
                body=lambda lang, b=bill: reminder_body(lang, b.balance, b.due_date),
                dedupe_key=f"due:{bill.id}:{stage}", bill=bill,
            ):
                created += 1
    return created


def _claim_batch(limit):
    now = timezone.now()
    # Release rows stuck in "sending" (e.g. the process crashed mid-send).
    SmsMessage.objects.filter(status=SmsMessage.Status.SENDING, claimed_at__lt=now - STALE_CLAIM).update(
        status=SmsMessage.Status.PENDING
    )
    with transaction.atomic():
        ids = list(
            SmsMessage.objects.select_for_update(skip_locked=True)
            .filter(status=SmsMessage.Status.PENDING, next_attempt_at__lte=now)
            .order_by("id")
            .values_list("id", flat=True)[:limit]
        )
        SmsMessage.objects.filter(id__in=ids).update(status=SmsMessage.Status.SENDING, claimed_at=now)
    return SmsMessage.objects.filter(id__in=ids).select_related("payment").order_by("id")


PAYMENT_CANCELLED_ERROR = "Not sent: the payment was cancelled."


def process_outbox(limit=100, gateway=None):
    gateway = gateway or get_gateway()
    from orgs.models import Organization

    sent = failed = 0
    batch = list(_claim_batch(limit))
    # Operators whose SMS the superadmin switched off: no SMS goes out or is charged (WhatsApp still goes).
    stopped = set(Organization.objects.filter(id__in={m.organization_id for m in batch}, sms_enabled=False)
                  .values_list("id", flat=True))
    for msg in batch:
        if msg.organization_id in stopped and msg.channel != "whatsapp":
            msg.status = SmsMessage.Status.FAILED
            msg.last_error = SMS_STOPPED_ERROR
            msg.claimed_at = None
            msg.save(update_fields=["status", "last_error", "claimed_at", "updated_at"])
            failed += 1
            continue
        # Receipt for a payment the owner cancelled before it went out: never send it.
        if msg.payment_id and msg.payment.status == "cancelled":
            msg.status = SmsMessage.Status.FAILED
            msg.last_error = PAYMENT_CANCELLED_ERROR
            msg.claimed_at = None
            msg.save(update_fields=["status", "last_error", "claimed_at", "updated_at"])
            failed += 1
            continue
        # LCO Desk billing: free SMS this month first, then a paid credit, else not sent.
        charge = reserve_sms(msg.organization_id)
        if charge is None:
            msg.status = SmsMessage.Status.FAILED
            msg.last_error = NO_BALANCE_ERROR
            msg.claimed_at = None
            msg.save(update_fields=["status", "last_error", "claimed_at", "updated_at"])
            failed += 1
            continue
        if msg.channel == "whatsapp":
            from .customer_whatsapp import send as send_whatsapp

            result = send_whatsapp(msg)
        else:
            result = gateway.send(msg)
        msg.attempts += 1
        if result.ok:
            msg.status = SmsMessage.Status.SENT
            msg.sent_at = timezone.now()
            msg.provider_ref = result.provider_ref[:100]
            msg.last_error = ""
            msg.billed_as = charge
            sent += 1
        else:
            release_sms(msg.organization_id, charge)
            msg.last_error = result.error[:1000]
            if msg.attempts >= settings.SMS_MAX_ATTEMPTS:
                msg.status = SmsMessage.Status.FAILED
                failed += 1
                if msg.channel == "whatsapp":
                    msg.save()
                    sms_receipt_instead(msg)
            else:
                msg.status = SmsMessage.Status.PENDING
                msg.next_attempt_at = timezone.now() + timedelta(minutes=2 ** msg.attempts)
            log.warning("SMS %s attempt %s failed: %s", msg.id, msg.attempts, msg.last_error)
        msg.claimed_at = None
        msg.save()
    return {"sent": sent, "failed": failed}


def queue_group_payment_sms(payments, whatsapp_failed=False):
    """Several packs paid together: ONE receipt SMS with the total (same rules as a single receipt)."""
    payments = [p for p in payments if p.amount > 0]
    if not payments:
        return []
    first = payments[0]
    customer, org = first.customer, first.organization
    if not should_send_for(customer, org.internet_payment_sms_enabled):
        return []
    if not whatsapp_failed and _whatsapp_receipt_instead(customer):
        return []
    total = sum((p.amount for p in payments), Decimal(0))
    msg = enqueue_customer_sms(
        customer=customer, kind=SmsMessage.Kind.PAYMENT_RECEIPT,
        body=lambda lang: receipt_body(lang, total, first.receipt_no, Decimal(0),
                                       timezone.localdate(first.collected_at)),
        dedupe_key=f"receipt:{first.id}:customer", payment=first,
    )
    return [msg] if msg else []


def sms_receipt_instead(msg):
    """A WhatsApp receipt that could not be sent or delivered (customer not on WhatsApp, Meta refused it ...):
    queue the normal SMS receipt instead, so the customer still gets one. Same rules as any receipt SMS
    (cable always, broadband only if SMS receipts are on). Never for a cancelled payment."""
    if msg.channel != "whatsapp" or msg.kind != SmsMessage.Kind.PAYMENT_RECEIPT or msg.payment_id is None:
        return []
    if not Organization.objects.filter(pk=msg.organization_id, sms_enabled=True).exists():
        return []  # SMS switched off by the superadmin: nothing to fall back to
    payment = msg.payment
    if payment.status != payment.Status.VALID:
        return []
    from billing.receipt_pdf import group_of

    try:
        group = [p for p in group_of(payment) if p.status == p.Status.VALID]
        if len(group) > 1:
            return queue_group_payment_sms(group, whatsapp_failed=True)
        return queue_payment_sms(payment, whatsapp_failed=True)
    except Exception:  # the fallback must never break the outbox or the webhook
        log.exception("SMS receipt fallback failed for message %s", msg.id)
        return []

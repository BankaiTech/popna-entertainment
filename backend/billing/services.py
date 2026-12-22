import calendar
from datetime import date, timedelta
from decimal import Decimal

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import F, Q
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from core.audit import audit
from customers.models import Customer
from orgs.models import Organization

from .models import Bill, Payment, ReceiptCounter


def month_start(d):
    return date(d.year, d.month, 1)


def parse_period(value):
    """'2026-11' -> date(2026, 11, 1)"""
    try:
        year, month = (int(x) for x in value.split("-")[:2])
        return date(year, month, 1)
    except (ValueError, AttributeError):
        raise ValidationError({"period": "Use YYYY-MM, e.g. 2026-11."})


def due_date_for(customer, period):
    last_day = calendar.monthrange(period.year, period.month)[1]
    return date(period.year, period.month, min(customer.effective_due_day(), last_day))


def refresh_due_dates(provider, today=None):
    """
    A cable provider's cut-off date changed: move the due date of this and later months' open bills
    of its customers (those without their own due day), so reminders and the cut-off list follow it.
    Returns how many bills changed.
    """
    today = today or timezone.localdate()
    bills = Bill.objects.filter(
        organization_id=provider.organization_id, period__gte=month_start(today),
        status__in=[Bill.Status.UNPAID, Bill.Status.PARTIAL], customer__due_day__isnull=True,
        customer__plan__category="cable", customer__plan__provider__iexact=provider.name,
    ).select_related("customer__plan", "customer__organization")
    changed = 0
    for bill in bills:
        new_due = due_date_for(bill.customer, bill.period)
        if bill.due_date != new_due:
            bill.due_date = new_due
            bill.save(update_fields=["due_date"])
            changed += 1
    return changed


def opening_status(amount_due):
    """
    Every bill starts unpaid, also a ₹0 bill (100% permanent discount = free connection).
    The operator still has to renew a free box in the provider's portal, so staff mark it paid by hand
    each month; until then it shows as unpaid and in the cut-off list (but gets no reminder SMS).
    """
    return Bill.Status.UNPAID


def settle_status(bill):
    """Bill.refresh_status, except a bill with nothing to pay is paid only once a payment row marks it."""
    bill.refresh_status()
    if bill.status == Bill.Status.CANCELLED:
        return
    if bill.amount_paid <= 0 and bill.amount_due - bill.discount <= 0:
        marked = Payment.objects.filter(bill=bill, status=Payment.Status.VALID).exists()
        bill.status = Bill.Status.PAID if marked else Bill.Status.UNPAID


def _renew_internet(customer, bill, today=None):
    """Internet: bill fully paid -> extend validity from the old expiry (paid early) or from today."""
    today = today or timezone.localdate()
    bill.previous_valid_until = customer.valid_until
    start = max(bill.period, today)
    customer.valid_until = start + timedelta(days=customer.validity_days())
    bill.renewed_to = customer.valid_until
    customer.save(update_fields=["valid_until", "updated_at"])


def _renew_addon(addon, bill, today=None):
    """Add-on pack bill fully paid -> extend that pack from its old expiry (paid early) or from today."""
    today = today or timezone.localdate()
    bill.previous_valid_until = addon.valid_until
    start = max(bill.period, today)
    addon.valid_until = start + timedelta(days=addon.validity_days())
    bill.renewed_to = addon.valid_until
    addon.save(update_fields=["valid_until", "updated_at"])


def addon_bill(addon, today=None):
    """The bill a payment for this pack goes against: its open renewal bill, or a new one starting at the
    pack's expiry (or today if it already ended)."""
    from customers.models import CustomerAddon  # noqa: F401  (documents the relation)

    today = today or timezone.localdate()
    open_bill = (Bill.objects.filter(addon=addon, status__in=[Bill.Status.UNPAID, Bill.Status.PARTIAL])
                 .order_by("-period").first())
    if open_bill:
        return open_bill
    start = addon.valid_until if addon.valid_until and addon.valid_until >= today else today
    amount = addon.price()
    bill, _ = Bill.objects.get_or_create(
        addon=addon, period=start,
        defaults={"organization_id": addon.organization_id, "customer_id": addon.customer_id,
                  "amount_due": amount, "due_date": start, "status": opening_status(amount)},
    )
    return bill


def get_or_create_bill(customer, period):
    amount = customer.monthly_amount()
    bill, _ = Bill.objects.get_or_create(
        customer=customer,
        period=period,
        addon=None,
        defaults={
            "organization_id": customer.organization_id,
            "amount_due": amount,
            "due_date": due_date_for(customer, period),
            "status": opening_status(amount),
        },
    )
    return bill


@transaction.atomic
def reprice_open_bills(customer, today=None):
    """
    The plan or permanent discount changed: open bills (not yet fully paid) take the new monthly amount,
    so the customer is asked for the right money. Paid and cancelled bills are history and stay as they are.
    Cable: only this month's bill. Internet: the open renewal bill.
    """
    today = today or timezone.localdate()
    bills = Bill.objects.select_for_update().filter(
        customer=customer, addon__isnull=True, status__in=[Bill.Status.UNPAID, Bill.Status.PARTIAL]
    )
    if customer.is_cable:
        bills = bills.filter(period__gte=month_start(today))
    amount = customer.monthly_amount()
    changed = 0
    for bill in bills:
        if bill.amount_due == amount:
            continue
        bill.amount_due = amount
        settle_status(bill)
        fields = ["amount_due", "status", "updated_at"]
        if bill.status == Bill.Status.PAID and not customer.is_cable:
            _renew_internet(customer, bill, today)
            fields += ["previous_valid_until", "renewed_to"]
        bill.save(update_fields=fields)
        changed += 1
    return changed


def ensure_this_months_bill(customer, today=None):
    """New / imported / re-activated cable customer: make this month's bill now, as the scheduler would."""
    today = today or timezone.localdate()
    if (customer.is_cable and customer.status == Customer.Status.ACTIVE
            and today.day >= settings.BILL_GENERATION_DAY):
        return get_or_create_bill(customer, month_start(today))
    return None


def current_bill(customer, today=None):
    """
    The bill a collection goes against.
    Cable:    this month's bill (due on the provider's fixed cut-off day).
    Internet: the open renewal bill, or a new one starting at expiry (or today if already expired).
    """
    today = today or timezone.localdate()
    if customer.is_cable:
        return get_or_create_bill(customer, month_start(today))
    open_bill = (
        Bill.objects.filter(customer=customer, addon__isnull=True, status__in=[Bill.Status.UNPAID, Bill.Status.PARTIAL])
        .order_by("-period").first()
    )
    if open_bill:
        return open_bill
    start = customer.valid_until if customer.valid_until and customer.valid_until >= today else today
    amount = customer.monthly_amount()
    bill, _ = Bill.objects.get_or_create(
        customer=customer, period=start, addon=None,
        defaults={"organization_id": customer.organization_id, "amount_due": amount,
                  "due_date": start, "status": opening_status(amount)},
    )
    return bill


def generate_internet_renewals(today=None, organization=None):
    """Daily: create the renewal bill for internet customers whose plan expires soon. Safe to rerun."""
    today = today or timezone.localdate()
    customers = Customer.objects.filter(
        status=Customer.Status.ACTIVE, plan__category="internet", valid_until__isnull=False,
        organization__status=Organization.Status.ACTIVE,
    ).select_related("plan", "organization")
    if organization is not None:
        customers = customers.filter(organization=organization)
    created = 0
    for c in customers:
        window = max(c.organization.reminder_days_before, c.organization.second_reminder_days_before or 0)
        if (c.valid_until - today).days > window:
            continue
        if Bill.objects.filter(customer=c, addon__isnull=True, status__in=[Bill.Status.UNPAID, Bill.Status.PARTIAL]).exists():
            continue
        amount = c.monthly_amount()
        bill, made = Bill.objects.get_or_create(
            customer=c, period=c.valid_until, addon=None,
            defaults={"organization_id": c.organization_id, "amount_due": amount,
                      "due_date": c.valid_until, "status": opening_status(amount)},
        )
        created += int(made)
    return created


def generate_bills(period, organization=None):
    """Monthly cable bills (internet renews on its own dates). Safe to run many times."""
    customers = Customer.objects.filter(
        status=Customer.Status.ACTIVE, plan__category="cable"
    ).select_related("plan", "organization")
    if organization is not None:
        customers = customers.filter(organization=organization)
    customers = customers.filter(organization__status=Organization.Status.ACTIVE)
    existing = set(Bill.objects.filter(period=period).values_list("customer_id", flat=True))
    new_bills = [
        Bill(
            organization_id=c.organization_id,
            customer=c,
            period=period,
            amount_due=c.monthly_amount(),
            due_date=due_date_for(c, period),
            status=opening_status(c.monthly_amount()),
        )
        for c in customers
        if c.id not in existing
    ]
    Bill.objects.bulk_create(new_bills, ignore_conflicts=True)
    return len(new_bills)


def _unique_verify_code():
    from .models import new_verify_code

    for _ in range(10):
        code = new_verify_code()
        if not Payment.objects.filter(verify_code=code).exists():
            return code
    raise RuntimeError("Could not make a receipt verify code")


def _next_receipt_no(org):
    # Row lock so two agents saving at the same moment never get the same receipt number.
    try:
        with transaction.atomic():
            ReceiptCounter.objects.get_or_create(organization=org)
    except IntegrityError:
        pass  # created by a parallel request
    counter = ReceiptCounter.objects.select_for_update().get(organization=org)
    ReceiptCounter.objects.filter(pk=counter.pk).update(last_number=F("last_number") + 1)
    return f"{org.code}-{counter.last_number + 1:06d}"


DUPLICATE_PAYMENT_WINDOW = timedelta(seconds=90)


OFFLINE_MAX_AGE = timedelta(days=3)


def find_client_ref(org, client_ref):
    """A payment already saved for this tap (retry / offline sync), or None."""
    if not client_ref:
        return None
    return Payment.objects.filter(organization=org, client_ref=client_ref).first()


@transaction.atomic
def record_payment(*, user, customer, amount, method, bill=None, latitude=None, longitude=None,
                   accuracy=None, note="", discount=0, client_ref=None, offline_collected_at=None,
                   group_ref="", notify=True):
    from notifications.customer_whatsapp import queue_customer_whatsapp_receipt
    from notifications.services import queue_payment_sms
    from tracking.models import DutySession, LocationPing

    org = customer.organization
    if offline_collected_at is not None:
        now = timezone.now()
        if offline_collected_at > now + timedelta(minutes=5):
            raise ValidationError({"offline_collected_at": "The phone's date and time are wrong. Fix them and sync again."})
        if offline_collected_at < now - OFFLINE_MAX_AGE:
            raise ValidationError({"offline_collected_at": "This offline payment is older than 3 days. Ask the office to enter it."})
    amount = Decimal(amount)
    discount = Decimal(discount or 0)
    # user=None: the customer paid online himself (billing/online.py); no staff rules apply.
    if user is None and method != Payment.Method.ONLINE:
        raise ValidationError({"detail": "Only an online payment can be saved without a staff member."})
    if user is not None and method == Payment.Method.ONLINE:
        raise ValidationError({"method": "Online payments are saved automatically when the customer pays."})
    if discount and (user is None or user.role not in ("owner", "manager")):
        raise ValidationError({"discount": "Only the owner or manager can give a discount."})
    if amount < 0 or discount < 0:
        raise ValidationError({"amount": "Enter an amount to collect."})
    is_field_staff = user is not None and user.role in ("agent", "technician")

    if is_field_staff and org.require_gps_for_collection and (latitude is None or longitude is None):
        raise ValidationError({"location": "Location is required to record a collection. Turn on GPS."})

    session = None
    if is_field_staff and org.tracking_enabled:
        if offline_collected_at is not None:
            # Collected with no internet: the agent must have been on duty at that time (may be checked out now).
            t = offline_collected_at
            session = (DutySession.objects.filter(user=user, started_at__lte=t)
                       .filter(Q(ended_at__isnull=True) | Q(ended_at__gte=t)).order_by("-started_at").first())
        else:
            session = DutySession.objects.filter(user=user, ended_at__isnull=True).first()
        if org.require_checkin_for_collection and session is None:
            raise ValidationError({"duty": "Check in for duty before collecting payments."})

    if bill is None:
        bill = current_bill(customer)
    bill = Bill.objects.select_for_update().get(pk=bill.pk)
    was_paid = bill.status == Bill.Status.PAID
    if bill.customer_id != customer.id:
        raise ValidationError({"bill_id": "This bill belongs to a different customer."})
    if bill.status == Bill.Status.CANCELLED:
        raise ValidationError({"bill_id": "This bill is cancelled."})
    if bill.status == Bill.Status.PAID:
        raise ValidationError({"amount": "Nothing is due for this customer."})
    if bill.balance <= 0:
        # Free connection (₹0 bill): "Mark paid" records a ₹0 payment for this month.
        if amount + discount > 0:
            raise ValidationError({"amount": "This is a free connection. Mark it paid without an amount."})
    elif amount + discount <= 0:
        raise ValidationError({"amount": "Enter an amount to collect."})
    if amount + discount > bill.balance:
        raise ValidationError({"amount": f"Amount is more than the balance (Rs.{bill.balance})."})
    # Double tap / retry on a slow network: the same person saving the same amount on the same bill
    # moments apart is the same payment. The bill row is locked above, so the second request sees the first.
    if amount > 0 and user is not None and Payment.objects.filter(
            bill=bill, collected_by=user, amount=amount, status=Payment.Status.VALID,
            collected_at__gte=timezone.now() - DUPLICATE_PAYMENT_WINDOW).exists():
        raise ValidationError({"amount": "This payment was just saved. Check Receipts before collecting again."})

    payment = Payment.objects.create(
        organization=org,
        bill=bill,
        customer=customer,
        amount=amount,
        discount=discount,
        method=method,
        collected_by=user,
        latitude=latitude,
        longitude=longitude,
        location_accuracy_m=accuracy,
        receipt_no=_next_receipt_no(org),
        note=note,
        client_ref=client_ref or None,
        offline_collected_at=offline_collected_at,
        group_ref=group_ref,
        verify_code=_unique_verify_code(),
        # Field staff saying "UPI" / "card" / "other": the owner checks it reached the account.
        office_check=(Payment.OfficeCheck.PENDING if is_field_staff and method != Payment.Method.CASH and amount > 0
                      else Payment.OfficeCheck.NONE),
    )
    bill.amount_paid += amount
    bill.discount += discount
    settle_status(bill)
    payment.balance_after = max(bill.balance, Decimal("0"))
    payment.save(update_fields=["balance_after"])
    fields = ["amount_paid", "discount", "status", "updated_at"]
    if not was_paid and bill.status == Bill.Status.PAID and not customer.is_cable:
        # Internet: renew validity — from the old expiry if paid in advance, else from today.
        if bill.addon_id:
            _renew_addon(bill.addon, bill)
        else:
            _renew_internet(customer, bill)
        fields += ["previous_valid_until", "renewed_to"]
    bill.save(update_fields=fields)

    if latitude is not None and longitude is not None and session is not None:
        LocationPing.objects.create(
            organization=org, user=user, session=session, latitude=latitude, longitude=longitude,
            accuracy_m=accuracy, source=LocationPing.Source.PAYMENT,
            recorded_at=offline_collected_at or timezone.now(),
        )

    # Outbox pattern: SMS rows are written in the SAME transaction, then sent by the scheduler.
    # Several packs paid together: the caller sends ONE message for the whole group (notify=False here).
    if notify:
        queue_payment_sms(payment)
        queue_customer_whatsapp_receipt([payment])
    audit(user, "payment_recorded", payment, receipt=payment.receipt_no, amount=amount, method=method)
    return payment


@transaction.atomic
def cancel_payment(*, user, payment, reason):
    payment = Payment.objects.select_for_update().get(pk=payment.pk)
    if payment.status == Payment.Status.CANCELLED:
        raise ValidationError({"detail": "Payment is already cancelled."})
    if payment.method == Payment.Method.ONLINE:
        # The money really reached the operator through Cashfree: hiding the receipt would hide that money.
        raise ValidationError({"detail": "An online payment can't be cancelled. Refund it from Cashfree if it was a mistake."})
    bill = Bill.objects.select_for_update().get(pk=payment.bill_id)
    was_paid = bill.status == Bill.Status.PAID
    # Mark the payment cancelled first, so a ₹0 "mark paid" bill goes back to unpaid.
    Payment.objects.filter(pk=payment.pk).update(status=Payment.Status.CANCELLED)
    bill.amount_paid -= payment.amount
    bill.discount -= payment.discount
    settle_status(bill)
    bill.save(update_fields=["amount_paid", "discount", "status", "updated_at"])
    customer = payment.customer
    if was_paid and bill.status != Bill.Status.PAID and not customer.is_cable:
        if bill.addon_id:  # undo the pack's renewal
            bill.addon.valid_until = bill.previous_valid_until
            bill.addon.save(update_fields=["valid_until", "updated_at"])
        else:
            customer.valid_until = bill.previous_valid_until  # undo the renewal
            customer.save(update_fields=["valid_until", "updated_at"])
    payment.status = Payment.Status.CANCELLED
    payment.cancelled_by = user
    payment.cancelled_at = timezone.now()
    payment.cancel_reason = reason
    payment.save(update_fields=["status", "cancelled_by", "cancelled_at", "cancel_reason", "updated_at"])
    # Its receipt SMS, if still waiting in the outbox, must not go out ("₹250 received" for a cancelled payment).
    from notifications.models import SmsMessage
    from notifications.services import PAYMENT_CANCELLED_ERROR

    SmsMessage.objects.filter(payment=payment, status__in=[SmsMessage.Status.PENDING, SmsMessage.Status.FAILED]).update(
        status=SmsMessage.Status.FAILED, last_error=PAYMENT_CANCELLED_ERROR, updated_at=timezone.now())
    audit(user, "payment_cancelled", payment, receipt=payment.receipt_no, reason=reason)
    return payment


def month_bills(org, period):
    """This month's bills: cable = the month's bill; broadband (main plan and OTT / IPTV packs) = renewals
    falling due this month (their period is the renewal start, any day). Used by the dashboard and day summary."""
    from datetime import timedelta as _td

    from django.db.models import Q

    next_month = (period + _td(days=32)).replace(day=1)
    return Bill.objects.filter(organization=org).filter(
        Q(customer__plan__category="cable", period=period)
        | Q(customer__plan__category="internet", due_date__gte=period, due_date__lt=next_month))


"""
The owner's end-of-day summary: what came in today, who collected it, cash still with staff, what is still due.

Saved every night at SCHEDULE_OWNER_SUMMARY_AT (8 PM) for each active operator, pushed to the owner's and
managers' phones (core/push.py) and, where the superadmin switched it on, sent to the owner on WhatsApp
(core/whatsapp.py, template WHATSAPP_SUMMARY_TEMPLATE). The dashboard shows it any time: today's numbers
live, past days as saved. Later: the same text can go by SMS once a DLT template for it is approved.
"""
import logging
from datetime import date, timedelta
from decimal import Decimal

from django.conf import settings
from django.db.models import Count, F, Q, Sum
from django.utils import timezone

from billing.cash import cash_rows
from billing.models import Bill, Payment
from billing.services import month_start
from complaints.models import Complaint
from orgs.models import Organization

from .models import DailySummary
from .permissions import Roles

log = logging.getLogger(__name__)
ZERO = Decimal("0")


def _money(v):
    return str((v or ZERO).quantize(Decimal("0.01")))


def build(org, day):
    """Numbers for one operator and one day (IST). Pure read; nothing is saved here."""
    paid = Payment.objects.filter(organization=org, status=Payment.Status.VALID, collected_at__date=day)
    t = paid.aggregate(
        total=Sum("amount"), count=Count("id"),
        cash=Sum("amount", filter=Q(method=Payment.Method.CASH)),
        upi=Sum("amount", filter=Q(method=Payment.Method.UPI)),
        online=Sum("amount", filter=Q(method=Payment.Method.ONLINE)),
        other=Sum("amount", filter=Q(method__in=[Payment.Method.CARD, Payment.Method.OTHER])),
    )
    by_staff = [
        {"name": r["collected_by__name"] or r["collected_by__username"] or None,
         "online": r["collected_by__id"] is None, "total": _money(r["total"]), "count": r["count"]}
        for r in paid.values("collected_by__id", "collected_by__name", "collected_by__username")
        .annotate(total=Sum("amount"), count=Count("id")).order_by("-total")
    ]
    cancelled = Payment.objects.filter(organization=org, status=Payment.Status.CANCELLED,
                                       cancelled_at__date=day).aggregate(total=Sum("amount"), count=Count("id"))

    staff_cash = [r for r in cash_rows(org) if r["in_hand"] > 0]

    period = month_start(day)
    next_month = (period + timedelta(days=32)).replace(day=1)
    # Cable: this month's bill. Broadband (main plan and OTT / IPTV packs): renewals falling due this month.
    bills = Bill.objects.filter(organization=org).filter(
        Q(customer__plan__category="cable", period=period)
        | Q(customer__plan__category="internet", due_date__gte=period, due_date__lt=next_month))
    open_bills = bills.filter(status__in=[Bill.Status.UNPAID, Bill.Status.PARTIAL])
    pending = open_bills.aggregate(
        count=Count("id"), amount=Sum(F("amount_due") - F("discount") - F("amount_paid")))
    month_paid = Payment.objects.filter(organization=org, status=Payment.Status.VALID,
                                        collected_at__date__gte=period, collected_at__date__lte=day)

    return {
        "date": day.isoformat(),
        "collected": {"total": _money(t["total"]), "count": t["count"], "cash": _money(t["cash"]),
                      "upi": _money(t["upi"]), "online": _money(t["online"]), "other": _money(t["other"])},
        "by_staff": by_staff,
        "cancelled": {"count": cancelled["count"], "total": _money(cancelled["total"])},
        "cash_with_staff": {
            "total": _money(sum((r["in_hand"] for r in staff_cash), ZERO)),
            "rows": [{"name": r["name"], "in_hand": _money(r["in_hand"])} for r in staff_cash],
        },
        "month": {
            "period": period.isoformat(),
            "bills": bills.count(),
            "pending_count": pending["count"],
            "pending_amount": _money(pending["amount"]),
            "collected": _money(month_paid.aggregate(s=Sum("amount"))["s"]),
        },
        "complaints_open": Complaint.objects.filter(organization=org, status__in=Complaint.OPEN_STATES).count(),
        "generated_at": timezone.now().isoformat(),
    }


def save(org, day):
    data = build(org, day)
    DailySummary.objects.update_or_create(organization=org, date=day, defaults={"data": data})
    return data


def notification_text(data):
    """Short enough for a phone notification. Plain English: the app opens in the owner's language."""
    c = data["collected"]
    m = data["month"]
    title = f"Today: ₹{_short(c['total'])} collected ({c['count']})"
    parts = []
    if Decimal(data["cash_with_staff"]["total"]) > 0:
        parts.append(f"Cash with staff ₹{_short(data['cash_with_staff']['total'])}")
    parts.append(f"{m['pending_count']} still to pay ₹{_short(m['pending_amount'])}")
    if data["cancelled"]["count"]:
        parts.append(f"{data['cancelled']['count']} receipt(s) cancelled")
    return title, " · ".join(parts)


def _short(amount):
    v = Decimal(amount)
    return f"{v:,.0f}" if v == v.to_integral() else f"{v:,.2f}"


def inr(amount):
    """₹ amount in Indian grouping, no paise when whole: 123456.50 → '1,23,456.50', 1200 → '1,200'."""
    v = Decimal(amount or 0).quantize(Decimal("0.01"))
    neg, v = v < 0, abs(v)
    whole, paise = divmod(v, 1)
    digits = str(int(whole))
    if len(digits) > 3:
        head, tail = digits[:-3], digits[-3:]
        head = ",".join([head[max(0, i - 2):i] for i in range(len(head), 0, -2)][::-1])
        digits = f"{head},{tail}"
    out = digits if not paise else f"{digits}.{int(paise * 100):02d}"
    return f"-{out}" if neg else out


def whatsapp_language(org):
    """Template language for the owner: their own app language, else the operator's, else Tamil.
    Only languages that have an approved version of the template (WHATSAPP_SUMMARY_LANGUAGES) are used."""
    owner = org.users.filter(role=Roles.OWNER, is_active=True).order_by("id").first()
    lang = (owner.language if owner else "") or org.app_language or "ta"
    allowed = [x.strip() for x in settings.WHATSAPP_SUMMARY_LANGUAGES.split(",") if x.strip()]
    return lang if lang in allowed else (allowed[0] if allowed else "en")


def whatsapp_params(org, data):
    """The 11 values of the day-summary template, in order (see docs/NOTIFICATIONS.md for its text)."""
    c, m = data["collected"], data["month"]
    day = date.fromisoformat(data["date"])
    return [
        org.name,                                                  # {{1}} operator
        f"{day.day} {day:%b %Y}",                                  # {{2}} 16 Dec 2026
        inr(c["total"]), c["count"],                               # {{3}} collected, {{4}} receipts
        inr(c["cash"]), inr(c["upi"]),                             # {{5}} cash, {{6}} UPI
        inr(Decimal(c["online"]) + Decimal(c["other"])),           # {{7}} online / card / other
        inr(data["cash_with_staff"]["total"]),                     # {{8}} cash still with staff
        m["pending_count"], inr(m["pending_amount"]),              # {{9}} bills, {{10}} amount still to pay
        data["complaints_open"],                                   # {{11}} open complaints
    ]


def send_whatsapp(org, day, data, force=False):
    """WhatsApp the day summary to the owner once per day. Returns True when Meta accepted it.
    force=True (manage.py whatsapp_test) sends even if it is switched off or was already sent."""
    from .whatsapp import WhatsAppError, send_template

    row = DailySummary.objects.filter(organization=org, date=day).first()
    if not force:
        if not org.whatsapp_summary_enabled or (row and row.whatsapp_sent_at):
            return False
    try:
        msg_id = send_template(org.owner_mobile, settings.WHATSAPP_SUMMARY_TEMPLATE,
                               whatsapp_language(org), whatsapp_params(org, data))
    except WhatsAppError as e:
        # log.error reaches Sentry, so an expired token or a paused template is noticed the same night.
        log.error("WhatsApp day summary failed for org %s: %s", org.id, e)
        if row and not force:
            row.whatsapp_error = str(e)[:300]
            row.save(update_fields=["whatsapp_error"])
        if force:
            raise
        return False
    if row and not force:
        row.whatsapp_sent_at, row.whatsapp_message_id, row.whatsapp_error = timezone.now(), msg_id[:100], ""
        row.save(update_fields=["whatsapp_sent_at", "whatsapp_message_id", "whatsapp_error"])
    return True


def send_nightly(today):
    """Daily job: save today's summary for every active operator, notify its owner and managers, and
    WhatsApp it to the owner where that is switched on."""
    from .push import send_to_users

    done = {"operators": 0, "notified": 0, "whatsapp": 0}
    for org in Organization.objects.filter(status=Organization.Status.ACTIVE):
        try:
            data = save(org, today)
        except Exception:  # one operator's bad data must not stop the others
            log.exception("daily summary failed for org %s", org.id)
            continue
        done["operators"] += 1
        title, body = notification_text(data)
        users = org.users.filter(is_active=True, role__in=Roles.OFFICE)
        done["notified"] += send_to_users(users, title=title, body=body,
                                          url=f"/admin/dashboard?summary={today.isoformat()}", tag=f"summary-{today}")
        try:
            done["whatsapp"] += send_whatsapp(org, today, data)
        except Exception:  # never let WhatsApp stop the other operators' summaries
            log.exception("WhatsApp day summary crashed for org %s", org.id)
    return done

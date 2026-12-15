"""
The owner's end-of-day summary: what came in today, who collected it, cash still with staff, what is still due.

Saved every night at SCHEDULE_OWNER_SUMMARY_AT (9 PM) for each active operator and pushed to the owner's and
managers' phones (core/push.py). The dashboard shows it any time: today's numbers live, past days as saved.
Later: the same text can go by SMS once a DLT template for it is approved.
"""
import logging
from decimal import Decimal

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
    bills = Bill.objects.filter(organization=org, period=period)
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


def send_nightly(today):
    """Daily job: save today's summary for every active operator and notify its owner and managers."""
    from .push import send_to_users

    done = {"operators": 0, "notified": 0}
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
    return done

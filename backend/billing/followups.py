"""
GET /api/follow-ups?list=expiring|expired|unpaid — the owner's "who to chase" lists, each row with the customer's
phone and personal pay link (Call / WhatsApp buttons in the app).

expiring: broadband packs (main plan or OTT / IPTV add-on) ending in the next 7 days, not yet renewed.
expired:  broadband packs that ended (last 60 days), not renewed.
unpaid:   cable customers with 2 or more months not fully paid.
"""
from collections import defaultdict
from datetime import timedelta
from decimal import Decimal

from django.db.models import Count, F, Sum
from django.utils import timezone
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from core.mixins import require_org
from core.permissions import Roles, role_in
from customers.models import Customer, CustomerAddon

from .models import Bill, PaySticker
from .packs import plan_label

MAX_ROWS = 300
EXPIRING_DAYS = 7
EXPIRED_LOOKBACK_DAYS = 60


def _row(customer):
    return {"id": customer.id, "name": customer.name, "mobile": customer.mobile,
            "area": customer.area.name if customer.area_id else "", "box": customer.stb_number or customer.box_number,
            "pay_link": "", "items": [], "total": Decimal(0), "_customer": customer}


def _add_pay_links(org, rows):
    """Only for the rows returned (max MAX_ROWS), with one query for their stickers."""
    from notifications.customer_whatsapp import pay_link

    if not org.online_pay_enabled:
        return
    stickers = dict(PaySticker.objects.filter(customer_id__in=[r["id"] for r in rows], is_void=False)
                    .values_list("customer_id", "code"))
    for r in rows:
        r["pay_link"] = pay_link(r["_customer"], sticker_code=stickers.get(r["id"]))


def _broadband(org, start, end, today):
    """Packs whose valid_until is in [start, end]: main plans and active add-ons, grouped per customer."""
    rows = {}
    mains = (Customer.objects.filter(organization=org, status=Customer.Status.ACTIVE, plan__category="internet",
                                     valid_until__range=(start, end))
             .select_related("plan", "area", "organization"))
    for c in mains:
        r = rows.setdefault(c.id, _row(c))
        amount = c.monthly_amount()
        r["items"].append({"name": plan_label(c.plan), "valid_until": c.valid_until.isoformat(), "amount": str(amount)})
        r["total"] += amount
    addons = (CustomerAddon.objects.filter(organization=org, is_active=True, valid_until__range=(start, end),
                                           customer__status=Customer.Status.ACTIVE)
              .select_related("plan", "customer__plan", "customer__area", "customer__organization"))
    for a in addons:
        r = rows.get(a.customer_id) or rows.setdefault(a.customer_id, _row(a.customer))
        r["items"].append({"name": plan_label(a.plan), "valid_until": a.valid_until.isoformat(),
                           "amount": str(a.price())})
        r["total"] += a.price()
    out = sorted(rows.values(), key=lambda r: min(i["valid_until"] for i in r["items"]))
    for r in out:
        r["items"].sort(key=lambda i: i["valid_until"])
    return out


def _cable_unpaid(org, today):
    open_bills = (Bill.objects.filter(organization=org, addon__isnull=True, status__in=[Bill.Status.UNPAID,
                                                                                         Bill.Status.PARTIAL],
                                      customer__status=Customer.Status.ACTIVE, customer__plan__category="cable")
                  .values("customer_id")
                  .annotate(months=Count("id"), due=Sum(F("amount_due") - F("amount_paid") - F("discount")))
                  .filter(months__gte=2).order_by("-months", "-due"))[:MAX_ROWS]
    ids = [b["customer_id"] for b in open_bills]
    customers = {c.id: c for c in Customer.objects.filter(id__in=ids).select_related("plan", "area", "organization")}
    periods = defaultdict(list)
    for cid, period in (Bill.objects.filter(customer_id__in=ids, addon__isnull=True,
                                            status__in=[Bill.Status.UNPAID, Bill.Status.PARTIAL])
                        .order_by("period").values_list("customer_id", "period")):
        periods[cid].append(period.isoformat())
    out = []
    for b in open_bills:
        c = customers.get(b["customer_id"])
        if c is None:
            continue
        r = _row(c)
        r["months"] = b["months"]
        r["total"] = b["due"] or Decimal(0)
        r["items"] = [{"name": plan_label(c.plan), "period": p} for p in periods[c.id]]
        out.append(r)
    return out


@api_view(["GET"])
@permission_classes([role_in(*Roles.OFFICE)])
def follow_ups(request):
    org = require_org(request.user)
    today = timezone.localdate()
    which = request.query_params.get("list", "expiring")
    if which == "expiring":
        rows = _broadband(org, today, today + timedelta(days=EXPIRING_DAYS), today)
    elif which == "expired":
        rows = _broadband(org, today - timedelta(days=EXPIRED_LOOKBACK_DAYS), today - timedelta(days=1), today)
        rows.reverse()  # most recently expired first
    elif which == "unpaid":
        rows = _cable_unpaid(org, today)
    else:
        raise ValidationError({"list": "Use expiring, expired or unpaid."})
    rows = rows[:MAX_ROWS]
    if which != "unpaid":
        # Broadband: the link pays the packs listed. Cable: online pay takes this month's bill only, so a
        # message quoting several months carries no link (the operator collects the rest).
        _add_pay_links(org, rows)
    total = sum((r["total"] for r in rows), Decimal(0))
    for r in rows:
        r.pop("_customer", None)
        r["total"] = str(r["total"])
    return Response({"list": which, "count": len(rows), "total": str(total), "results": rows})

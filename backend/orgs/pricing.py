"""LCO Desk's price for an operator, by customers, with SMS included.

  Up to 500 customers      Rs 499 / month    500 SMS included each month
  501 - 1,500              Rs 799 / month    1,500 SMS
  1,501 - 3,000            Rs 1,299 / month  3,000 SMS
  More than 3,000          Rs 1,299 + Rs 40 per extra 100 customers; SMS included = number of customers

  3 / 6 / 12 months cost less (settings.PRICE_TIERS). Extra SMS beyond the included ones use paid credits
  (organization.sms_rate, Rs 0.35).

Who pays what (same rules for every operator, old and new):
  1. A special monthly fee set by the platform admin (organization.monthly_fee).
  2. Everyone else: the plan for their customers, counted when they renew (see counted_customers).

SMS included follows the plan PAID for (organization.plan_customers), not today's count: an operator who
renews for 500 customers and then grows gets the bigger plan's SMS at the next renewal, not before.
Operators who have not paid on these prices yet keep their own free SMS (sms_free_per_month).
"""
import math
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.conf import settings
from django.core.cache import cache
from django.db.models import Q
from django.utils import timezone

# Customers marked inactive who still paid recently are counted, so switching customers off just before
# renewing does not drop the price.
RECENT_PAYMENT_DAYS = 45


def _money(v):
    return Decimal(v).quantize(Decimal("1"), rounding=ROUND_HALF_UP)


def counted_customers(org, now=None):
    """Customers the price is for: active ones, plus any that paid in the last RECENT_PAYMENT_DAYS days."""
    from customers.models import Customer

    since = (now or timezone.now()) - timedelta(days=RECENT_PAYMENT_DAYS)
    return (Customer.objects.filter(organization=org)
            .filter(Q(status=Customer.Status.ACTIVE)
                    | Q(payments__collected_at__gte=since, payments__status="valid"))
            .distinct().count())


# Kept for older imports.
active_customers = counted_customers


def plan_for(count):
    """The plan for this many customers: {max, sms, prices{months: Rs}, custom, covers}."""
    tiers = settings.PRICE_TIERS
    for t in tiers:
        if count <= t["max"]:
            return {"max": t["max"], "sms": t["sms"], "prices": dict(t["prices"]), "custom": False,
                    "covers": t["max"]}
    top = tiers[-1]
    extra_hundreds = math.ceil((count - top["max"]) / 100)
    monthly = top["prices"][1] + settings.PRICE_PER_100_ABOVE_TOP * extra_hundreds
    prices = {m: _money(monthly * k) for m, k in settings.PRICE_MONTH_MULTIPLIERS.items()}
    covers = top["max"] + extra_hundreds * 100
    return {"max": None, "sms": covers, "prices": prices, "custom": True, "covers": covers}


def allowed_plans(count):
    """Plans an operator with `count` customers may buy: their own plan or a bigger listed one.
    Above the top plan there is only one choice (the plan for their count)."""
    need = plan_for(count)
    if need["custom"]:
        return [need["covers"]]
    return [t["max"] for t in settings.PRICE_TIERS if t["max"] >= need["covers"]]


def plan_choices(org, count=None):
    """Every listed plan (and the custom one above the top plan) with its prices, for the Plan page and the
    logged-in pricing page. `allowed` is False for plans smaller than the operator's customers."""
    count = counted_customers(org) if count is None else count
    ok = set(allowed_plans(count))
    covers = [t["max"] for t in settings.PRICE_TIERS]
    need = plan_for(count)
    if need["custom"]:
        covers.append(need["covers"])
    out = []
    for c in covers:
        plan = plan_for(c)
        one = plan["prices"][1]
        out.append({
            "plan_customers": plan["covers"], "custom": plan["custom"], "sms": plan["sms"],
            "allowed": plan["covers"] in ok, "current": org.plan_customers == plan["covers"],
            "options": [{"months": m, "amount": f"{_money(plan['prices'][m]):.2f}",
                         "save": f"{_money(one * m - plan['prices'][m]):.2f}"} for m in sorted(plan["prices"])],
        })
    return out


def effective_free_sms(org):
    """Free SMS this month: the paid plan's included SMS, never less than the operator's own setting."""
    if org.monthly_fee is not None or not org.plan_customers:
        return org.sms_free_per_month
    return max(org.sms_free_per_month, plan_for(org.plan_customers)["sms"])


def free_sms_limit_cached(org_id):
    """Used for every SMS sent: cached for 5 minutes (cleared when the organization is saved)."""
    from .models import Organization

    key = f"sms_free_limit:{org_id}"
    value = cache.get(key)
    if value is None:
        org = Organization.objects.filter(pk=org_id).first()
        value = effective_free_sms(org) if org else 0
        cache.set(key, value, 300)
    return value


def plan_summary(org):
    """What the Plan page shows about the price."""
    count = counted_customers(org)
    nxt = plan_for(count)
    paid = plan_for(org.plan_customers) if org.plan_customers else None
    return {
        "active_customers": count,
        "basis": "special" if org.monthly_fee is not None else "customers",
        # plan paid for now (None = not on customer-count prices yet)
        "plan_customers": org.plan_customers,
        "plan_custom": bool(paid and paid["custom"]),
        "sms_included": effective_free_sms(org),
        # what the next renewal costs for today's count
        "next_plan_customers": nxt["covers"],
        "next_plan_custom": nxt["custom"],
        "next_monthly": str(nxt["prices"][1]),
        "next_sms": nxt["sms"],
        "over_plan": bool(org.plan_customers) and count > org.plan_customers,
        "counted_note_days": RECENT_PAYMENT_DAYS,
        "choices": [] if org.monthly_fee is not None else plan_choices(org, count),
    }


def public_price_list():
    """Prices for the public pricing page (no login). Same numbers the server charges."""
    from .models import Organization

    default_rate = Organization._meta.get_field("sms_rate").default
    return {
        "tiers": [{"customers": t["max"], "sms": t["sms"],
                   "prices": {str(m): str(p) for m, p in sorted(t["prices"].items())}} for t in settings.PRICE_TIERS],
        "per_100_above_top": str(settings.PRICE_PER_100_ABOVE_TOP),
        "month_multipliers": {str(m): str(k) for m, k in settings.PRICE_MONTH_MULTIPLIERS.items()},
        "extra_sms_rate": str(default_rate),
        "counted_note_days": RECENT_PAYMENT_DAYS,
    }

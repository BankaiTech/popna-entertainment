"""LCO Desk's price for an operator, by active customers, with SMS included.

  Up to 500 customers      Rs 499 / month    500 SMS included each month
  501 - 1,500              Rs 799 / month    1,500 SMS
  1,501 - 3,000            Rs 1,299 / month  3,000 SMS
  More than 3,000          Rs 1,299 + Rs 40 per extra 100 customers; SMS included = number of customers

  3 / 6 / 12 months cost less (settings.PRICE_TIERS). Extra SMS beyond the included ones use paid credits
  (organization.sms_rate, Rs 0.35 for new operators).

Who pays what (first match wins):
  1. A special monthly fee set by the platform admin (organization.monthly_fee).
  2. Operators that joined before these prices: the old flat offer prices until organization.legacy_price_until.
  3. Everyone else: the plan for their number of active customers (counted when they renew).
"""
import math
from decimal import ROUND_HALF_UP, Decimal

from django.conf import settings
from django.core.cache import cache
from django.utils import timezone


def _money(v):
    return Decimal(v).quantize(Decimal("1"), rounding=ROUND_HALF_UP)


def active_customers(org):
    from customers.models import Customer

    return Customer.objects.filter(organization=org, status=Customer.Status.ACTIVE).count()


def legacy_active(org, today=None):
    today = today or timezone.localdate()
    return org.legacy_price_until is not None and today <= org.legacy_price_until


def plan_for(count):
    """The plan for this many active customers: {label_max, sms, prices{months: Rs}}."""
    tiers = settings.PRICE_TIERS
    for t in tiers:
        if count <= t["max"]:
            return {"max": t["max"], "sms": t["sms"], "prices": dict(t["prices"]), "custom": False}
    top = tiers[-1]
    extra_hundreds = math.ceil((count - top["max"]) / 100)
    monthly = top["prices"][1] + settings.PRICE_PER_100_ABOVE_TOP * extra_hundreds
    prices = {m: _money(monthly * k) for m, k in settings.PRICE_MONTH_MULTIPLIERS.items()}
    return {"max": None, "sms": count, "prices": prices, "custom": True}


def effective_free_sms(org, count=None):
    """Free SMS this month: the plan's included SMS, but never less than the operator's own setting."""
    if org.monthly_fee is not None or legacy_active(org):
        return org.sms_free_per_month
    count = active_customers(org) if count is None else count
    return max(org.sms_free_per_month, plan_for(count)["sms"])


def free_sms_limit_cached(org_id):
    """Used for every SMS sent: cached for 5 minutes so sending a batch does not count customers each time."""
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
    count = active_customers(org)
    plan = plan_for(count)
    return {
        "active_customers": count,
        "basis": "special" if org.monthly_fee is not None else "legacy" if legacy_active(org) else "customers",
        "plan_max": plan["max"],
        "plan_custom": plan["custom"],
        "plan_monthly": str(plan["prices"][1]),
        "plan_sms": plan["sms"],
        "sms_included": effective_free_sms(org, count),
        "legacy_until": org.legacy_price_until if legacy_active(org) else None,
        "new_plan_after_legacy": str(plan["prices"][1]) if legacy_active(org) else None,
    }

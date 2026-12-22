"""
Superadmin: clear one operator's customer data (customers, bills, receipts and what hangs off them), keeping the
operator itself, its logins, plans, areas, providers, stock and settings. Run from the Django admin
(Organizations -> action "Clear customer data"), which shows these counts and asks for the operator code first.

Deleted: online orders, receipts (payments), cash handovers, bills, complaints, day summaries, customers.
Unlinked (kept): QR stickers (reusable by the same operator), stock units, stock sales (they keep the customer's
name and mobile as text, so stock stays right), SMS log (so SMS billed to the operator still adds up).
"""
from django.db import transaction


def _models():
    from billing.models import Bill, CashHandover, OnlineOrder, PaySticker, Payment
    from complaints.models import Complaint
    from core.models import DailySummary
    from customers.models import Customer
    from inventory.models import Sale, StockUnit
    from notifications.models import SmsMessage
    return locals()


def counts(org):
    m = _models()
    paid_online = m["OnlineOrder"].objects.filter(organization=org, status="paid").count()
    return {
        "customers": m["Customer"].objects.filter(organization=org).count(),
        "bills": m["Bill"].objects.filter(organization=org).count(),
        "receipts": m["Payment"].objects.filter(organization=org).count(),
        "online_orders": m["OnlineOrder"].objects.filter(organization=org).count(),
        "paid_online_orders": paid_online,
        "cash_handovers": m["CashHandover"].objects.filter(organization=org).count(),
        "complaints": m["Complaint"].objects.filter(organization=org).count(),
        "day_summaries": m["DailySummary"].objects.filter(organization=org).count(),
        "stickers_unlinked": m["PaySticker"].objects.filter(organization=org, customer__isnull=False).count(),
        "sales_unlinked": m["Sale"].objects.filter(organization=org, customer__isnull=False).count(),
        "sms_kept": m["SmsMessage"].objects.filter(organization=org).count(),
        # Online payments still open or owed back to a customer: clearing is refused until they finish.
        "open_online_orders": m["OnlineOrder"].objects.filter(
            organization=org, status__in=["created", "refund_pending"]).count(),
    }


class OpenOnlineOrders(Exception):
    pass


@transaction.atomic
def clear(org, *, user):
    """Delete / unlink as described above. All or nothing. Returns the counts before clearing."""
    from core.audit import audit

    m = _models()
    before = counts(org)
    if before["open_online_orders"]:
        # A customer may still be paying, or is owed a refund: deleting the order would lose that money.
        raise OpenOnlineOrders(f"{before['open_online_orders']} online payment(s) are still open or being "
                               "refunded. Try again after they finish (usually within a few minutes).")
    # Messages not sent yet must not go to customers who no longer exist (and must not use credits).
    m["SmsMessage"].objects.filter(organization=org, status__in=["pending", "sending"]).update(
        status="failed", last_error="Customer data was cleared.")
    # Keep, but forget the customer / bill / receipt.
    m["PaySticker"].objects.filter(organization=org, customer__isnull=False).update(
        customer=None, linked_by=None, linked_at=None)
    m["StockUnit"].objects.filter(organization=org, customer__isnull=False).update(customer=None)
    m["Sale"].objects.filter(organization=org, customer__isnull=False).update(customer=None)
    m["SmsMessage"].objects.filter(organization=org).update(customer=None, bill=None, payment=None)
    # Delete, children first (bills / receipts / customers are protected while anything points at them).
    m["OnlineOrder"].objects.filter(organization=org).delete()
    m["Payment"].objects.filter(organization=org).delete()
    m["CashHandover"].objects.filter(organization=org).delete()
    m["Bill"].objects.filter(organization=org).delete()
    m["Complaint"].objects.filter(organization=org).delete()          # their updates go with them
    m["DailySummary"].objects.filter(organization=org).delete()
    m["Customer"].objects.filter(organization=org).delete()
    audit(user, "customer_data_cleared", org, **{k: v for k, v in before.items()})
    return before

"""Public "scan to verify" page for receipts. Anyone with the code (printed as a QR) sees that the receipt is
genuine: operator, receipt number, amount, date, and a masked customer name. Never the mobile number or address.
Codes are 10 random characters (31^10), and the endpoint is rate limited, so they cannot be guessed.
"""
import re
from decimal import Decimal

from rest_framework.decorators import api_view, authentication_classes, permission_classes, throttle_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle

from portal.auth import NoAuth

from .models import Payment

CODE_RE = re.compile(r"^[A-HJ-NP-Z2-9]{10}$")


def mask_name(name):
    """'Ramesh Kumar' -> 'Ra**** K****'"""
    out = []
    for word in (name or "").split():
        keep = 2 if len(word) > 3 else 1
        out.append(word[:keep] + "*" * max(len(word) - keep, 1))
    return " ".join(out)



@api_view(["GET"])
@authentication_classes([NoAuth])
@permission_classes([AllowAny])
@throttle_classes([ScopedRateThrottle])
def verify_receipt(request, code):
    code = (code or "").strip().upper()
    if not CODE_RE.match(code):
        return Response({"detail": "Receipt not found."}, status=404)
    p = (Payment.objects.select_related("organization", "customer", "bill", "collected_by")
         .filter(verify_code=code).first())
    if p is None:
        return Response({"detail": "Receipt not found."}, status=404)
    org = p.organization
    data = {
        "status": p.status,
        "receipt_no": p.receipt_no,
        "amount": p.amount,
        "method": p.method,
        "collected_at": p.offline_collected_at or p.collected_at,
        "period": p.bill.period.strftime("%Y-%m"),
        "customer": mask_name(p.customer.name),
        "operator": org.name,  # same name as on the printed receipt
        "operator_phone": org.contact_phone,
        "operator_gstin": (org.gstin or "").strip(),
        "cancelled_at": p.cancelled_at,
    }
    if p.group_ref:
        # Several packs paid together: show every pack and the total on the same receipt.
        from .packs import plan_label

        group = list(Payment.objects.filter(organization=org, group_ref=p.group_ref)
                     .select_related("bill__addon__plan", "customer__plan").order_by("id"))
        data["packs"] = [{"name": plan_label(g.bill.addon.plan if g.bill.addon_id else g.customer.plan),
                          "amount": str(g.amount), "receipt_no": g.receipt_no,
                          "cancelled": g.status == Payment.Status.CANCELLED} for g in group]
        data["total"] = str(sum((g.amount for g in group if g.status == Payment.Status.VALID), Decimal(0)))
    return Response(data)


verify_receipt.cls.throttle_scope = "receipt_verify"

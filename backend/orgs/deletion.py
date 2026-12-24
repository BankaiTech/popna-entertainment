"""
Delete an operator account (Google Play and App Store require this to be possible from inside the app).

Owner (Settings → Business Profile → Delete account):
    GET    /api/account/deletion          the pending request, or null
    POST   /api/account/deletion          {password, confirm: "<operator code>", reason?}  → asks for deletion
    DELETE /api/account/deletion          cancel the pending request

Platform admin (Superadmin → Sign-up requests → Account deletion):
    GET    /api/platform/deletion-requests
    POST   /api/platform/deletion-requests/<id>/complete   {confirm: "<operator code>"}

Completing deletes the operator's customer data (orgs.clear_data: customers, bills, payments, complaints ...),
signs out and disables every login of the operator, removes its business details and suspends it. LCO Desk's own
invoices to the operator stay (tax law). The public web page /delete-account/ explains the same steps.
"""
from django.db import transaction
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.decorators import api_view, permission_classes, throttle_classes
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle

from core.audit import audit
from core.permissions import Roles, role_in

from .models import AccountDeletionRequest, Organization


class DeletionThrottle(ScopedRateThrottle):
    scope = "account_deletion"


def _out(r):
    return None if r is None else {
        "id": r.id, "status": r.status, "reason": r.reason, "created_at": r.created_at, "closed_at": r.closed_at,
        "org_code": r.org_code, "org_name": r.org_name,
        "requested_by": r.requested_by.get_full_name() or r.requested_by.username if r.requested_by_id else "",
    }


def _pending(org):
    return AccountDeletionRequest.objects.filter(organization=org, status=AccountDeletionRequest.Status.PENDING).first()


class AskSerializer(serializers.Serializer):
    password = serializers.CharField(max_length=128, trim_whitespace=False)
    confirm = serializers.CharField(max_length=20)
    reason = serializers.CharField(max_length=500, required=False, allow_blank=True, default="")


@api_view(["GET", "POST", "DELETE"])
@permission_classes([role_in(Roles.OWNER)])
@throttle_classes([DeletionThrottle])
def my_deletion(request):
    org = request.user.organization
    if request.method == "GET":
        return Response({"request": _out(_pending(org)), "code": org.code})
    if request.method == "DELETE":
        r = _pending(org)
        if r is None:
            raise NotFound("There is no deletion request to cancel.")
        r.status, r.closed_at = AccountDeletionRequest.Status.CANCELLED, timezone.now()
        r.save(update_fields=["status", "closed_at"])
        audit(request.user, "account_deletion_cancelled", org)
        return Response({"request": None})

    form = AskSerializer(data=request.data)
    form.is_valid(raise_exception=True)
    if not request.user.check_password(form.validated_data["password"]):
        raise ValidationError({"password": "Password is not correct."})
    if form.validated_data["confirm"].strip().upper() != org.code.upper():
        raise ValidationError({"confirm": f"Type your operator code {org.code} to confirm."})
    r = _pending(org)
    if r is None:
        r = AccountDeletionRequest.objects.create(
            organization=org, org_code=org.code, org_name=org.name, requested_by=request.user,
            reason=form.validated_data["reason"].strip())
        audit(request.user, "account_deletion_requested", org)
    return Response({"request": _out(r)}, status=status.HTTP_201_CREATED)


@api_view(["GET"])
@permission_classes([role_in(Roles.PLATFORM_ADMIN)])
def deletion_requests(request):
    rows = AccountDeletionRequest.objects.select_related("requested_by")
    wanted = request.query_params.get("status")
    if wanted:
        rows = rows.filter(status=wanted)
    return Response({"results": [_out(r) for r in rows[:200]],
                     "pending": AccountDeletionRequest.objects.filter(status="pending").count()})


@api_view(["POST"])
@permission_classes([role_in(Roles.PLATFORM_ADMIN)])
def complete_deletion(request, pk):
    from accounts.models import User

    from .clear_data import OpenOnlineOrders, clear

    r = AccountDeletionRequest.objects.filter(pk=pk, status=AccountDeletionRequest.Status.PENDING).first()
    if r is None or r.organization_id is None:
        raise NotFound("No waiting deletion request with this id.")
    if str(request.data.get("confirm", "")).strip().upper() != r.org_code.upper():
        raise ValidationError({"confirm": f"Type the operator code {r.org_code} to confirm."})
    org = Organization.objects.get(pk=r.organization_id)
    try:
        with transaction.atomic():
            counts = clear(org, user=request.user)
            users = User.objects.filter(organization=org)
            for u in users:
                u.set_unusable_password()
                u.is_active = False
                u.save(update_fields=["password", "is_active"])
            _sign_out(users)
            org.status = Organization.Status.SUSPENDED
            # Business details the owner gave us; the operator code stays so old LCO Desk invoices still match.
            for field in ("owner_mobile", "extra_alert_mobiles", "contact_phone", "contact_email", "business_address",
                          "upi_id", "upi_payee_name", "gstin"):
                setattr(org, field, "")
            org.public_page_enabled = False
            org.save()
            r.status, r.closed_at = AccountDeletionRequest.Status.DONE, timezone.now()
            r.save(update_fields=["status", "closed_at"])
            audit(request.user, "account_deleted", org, customers=counts.get("customers", 0))
    except OpenOnlineOrders as e:
        raise ValidationError({"detail": str(e)}) from None
    return Response({"request": _out(r)})


def _sign_out(users):
    """Blacklist every refresh token of these users, so open apps are signed out at once."""
    try:
        from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken
    except ImportError:  # blacklist app not installed: disabled users can't refresh anyway
        return
    for t in OutstandingToken.objects.filter(user__in=users):
        BlacklistedToken.objects.get_or_create(token=t)

"""
"View as operator" for LCO Desk support (app owner only).

- The app owner gets a 30-minute, READ-ONLY access token for the operator's owner login.
- No refresh token: it simply stops after 30 minutes. The owner's password and sessions are untouched.
- Every write (POST/PUT/PATCH/DELETE) made with it is refused on the server, in the authentication step,
  so no screen or endpoint can skip the check.
- Each visit is recorded against the operator; the owner sees the list in Settings -> Business profile.
"""
from datetime import timedelta

from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework_simplejwt.tokens import AccessToken

from accounts.models import User
from core.models import AuditLog
from core.permissions import Roles, role_in

MINUTES = 30
ACTION = "support_view"


def issue(org, admin):
    owner = User.objects.filter(organization=org, role=Roles.OWNER).order_by("id").first()
    if owner is None:
        raise ValidationError({"detail": "This operator has no owner login."})
    if not owner.is_active:
        raise ValidationError({"detail": "This operator's owner login is switched off."})
    token = AccessToken.for_user(owner)
    token.set_exp(lifetime=timedelta(minutes=MINUTES))
    token["support_by"] = admin.id
    AuditLog.objects.create(organization=org, user=admin, action=ACTION, entity="Organization",
                            entity_id=str(org.pk), details={"owner": owner.username, "minutes": str(MINUTES)})
    return {"access": str(token), "username": owner.username, "minutes": MINUTES,
            "expires_at": token.payload["exp"]}


@api_view(["GET"])
@permission_classes([role_in(Roles.OWNER)])
def my_support_visits(request):
    """The operator owner: when LCO Desk support opened this account (last 20)."""
    rows = (AuditLog.objects.filter(organization=request.user.organization, action=ACTION)
            .select_related("user").order_by("-created_at")[:20])
    return Response([{"at": r.created_at, "by": (r.user.display_name if r.user else "LCO Desk support"),
                      "minutes": int(r.details.get("minutes") or MINUTES)} for r in rows])

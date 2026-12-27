import hashlib
import logging

from django.conf import settings
from django.core.cache import cache
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import status, viewsets
from rest_framework.decorators import api_view, permission_classes, throttle_classes
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.exceptions import AuthenticationFailed
from rest_framework_simplejwt.exceptions import InvalidToken, TokenError
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView

from core.audit import audit
from core.permissions import ReadWriteRoles, Roles

from core.validators import APP_LANGUAGES

from .authentication import AppLoginSerializer, StaffRefreshSerializer, end_all_sessions
from .models import User
from .serializers import MeSerializer, UserSerializer


LOCKED_MESSAGE = "Too many wrong passwords for this login. Try again after some time."
log = logging.getLogger("lcodesk.auth")


def _fail_key(username):
    return "login_fail:" + hashlib.sha256(username.strip().lower().encode()).hexdigest()


class LoginView(TokenObtainPairView):
    """Staff login. Two limits: per IP (throttle "login") and per login name (LOGIN_FAIL_LIMIT wrong
    passwords in LOGIN_LOCK_MINUTES, from any IPs). The answer never says whether the login name exists."""

    serializer_class = AppLoginSerializer
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "login"

    def post(self, request, *args, **kwargs):
        username = str(request.data.get("username") or "")[:150]
        key = _fail_key(username) if username.strip() else None
        if key and cache.get(key, 0) >= settings.LOGIN_FAIL_LIMIT:
            log.warning("login locked user=%r ip=%s", username[:40], request.META.get("REMOTE_ADDR"))
            return Response({"detail": LOCKED_MESSAGE, "code": "login_locked"}, status=status.HTTP_429_TOO_MANY_REQUESTS)
        try:
            response = super().post(request, *args, **kwargs)
        except (AuthenticationFailed, InvalidToken):
            self._failed(key, username, request)
            raise
        if response.status_code == 200:
            if key:
                cache.delete(key)
        elif response.status_code == 401:
            self._failed(key, username, request)
        return response

    @staticmethod
    def _failed(key, username, request):
        if not key:
            return
        try:
            n = cache.incr(key)
        except ValueError:
            cache.set(key, 1, settings.LOGIN_LOCK_MINUTES * 60)
            n = 1
        log.warning("login failed user=%r ip=%s count=%s", username[:40], request.META.get("REMOTE_ADDR"), n)


class RefreshView(TokenRefreshView):
    serializer_class = StaffRefreshSerializer
    permission_classes = [AllowAny]


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def logout_view(request):
    token = request.data.get("refresh")
    if token:
        try:
            RefreshToken(token).blacklist()
        except TokenError:
            pass
    return Response(status=status.HTTP_204_NO_CONTENT)


@api_view(["GET", "PATCH"])
@permission_classes([IsAuthenticated])
def me_view(request):
    """GET: who am I. PATCH {"language": "ta"}: remember the app language this person picked."""
    if request.method == "PATCH":
        lang = str(request.data.get("language", ""))
        if lang not in dict(APP_LANGUAGES):
            return Response({"language": "Unknown language."}, status=status.HTTP_400_BAD_REQUEST)
        request.user.language = lang
        request.user.save(update_fields=["language"])
    data = MeSerializer(request.user).data
    by = request.auth.get("support_by") if request.auth is not None else None
    if by is not None:  # "View as operator" (orgs/support_view.py): the app shows a read-only banner
        admin = User.objects.filter(pk=by).first()
        data["support_view"] = {"by": admin.display_name if admin else "LCO Desk support",
                                "expires_at": request.auth.get("exp")}
    return Response(data)


class UserViewSet(viewsets.ModelViewSet):
    """Platform admin: all users. Owner: own staff. Manager: read-only list of own staff."""

    serializer_class = UserSerializer
    permission_classes = [ReadWriteRoles]
    read_roles = (Roles.PLATFORM_ADMIN, Roles.OWNER, Roles.MANAGER)
    write_roles = (Roles.PLATFORM_ADMIN, Roles.OWNER)
    filterset_fields = ["role", "is_active", "organization"]
    search_fields = ["username", "name", "mobile"]

    def get_queryset(self):
        user = self.request.user
        qs = User.objects.select_related("organization").order_by("username")
        if user.role == Roles.PLATFORM_ADMIN:
            return qs
        return qs.filter(organization=user.organization).exclude(role=Roles.PLATFORM_ADMIN)

    def perform_create(self, serializer):
        try:
            obj = serializer.save()
        except DjangoValidationError as exc:
            raise ValidationError(exc.message_dict)
        audit(self.request.user, "user_created", obj, role=obj.role)

    def perform_destroy(self, instance):
        # Never hard-delete staff: their payments must keep pointing at them.
        if instance == self.request.user:
            raise ValidationError({"detail": "You cannot deactivate yourself."})
        if self.request.user.role == Roles.OWNER and instance.role not in Roles.TENANT[1:]:
            raise ValidationError({"detail": "Owners can deactivate managers, agents and technicians only."})
        instance.is_active = False
        instance.save(update_fields=["is_active"])
        end_all_sessions(instance)
        audit(self.request.user, "user_deactivated", instance)

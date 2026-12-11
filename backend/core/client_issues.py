"""
App health: the app reports its own slow (> 5 s) and failed API calls; the platform admin reads a summary.

POST /api/client-issues   any caller (even logged out or with an expired login), throttled per IP.
                          Who it was comes only from a correctly signed token, never from the body.
GET  /api/client-issues   platform admin only: summary + latest reports.
"""
import random
import re
from datetime import timedelta

import jwt
from django.db.models import Count, Q
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from rest_framework import serializers
from rest_framework.authentication import get_authorization_header
from rest_framework.decorators import api_view, authentication_classes, permission_classes, throttle_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import SimpleRateThrottle
from rest_framework_simplejwt.settings import api_settings as jwt_settings

from accounts.models import User
from core.models import ClientIssue
from core.permissions import Roles
from customers.models import Customer
from portal.auth import NoAuth

KEEP_DAYS = 30
MAX_PER_POST = 50
NETWORKS = {"slow-2g", "2g", "3g", "4g", "5g", "wifi", "ethernet", "cellular", "unknown"}
METHODS = {"GET", "POST", "PUT", "PATCH", "DELETE"}
DEVICES = {"android", "iphone", "ipad", "windows", "mac", "linux", "other"}
_NUM = re.compile(r"/\d+(?=/|$)")
_SAFE = re.compile(r"[^A-Za-z0-9/_\-.:]")


def clean_path(value, limit=160):
    """Address or screen without query string or numbers: /contacts/123?q=ravi -> /contacts/:id"""
    v = str(value or "").split("?", 1)[0].split("#", 1)[0].strip()
    v = re.sub(r"^https?://[^/]+", "", v)
    v = re.sub(r"^/api(?=/)", "", v)
    v = _NUM.sub("/:id", v)
    v = re.sub(r"/[0-9a-fA-F-]{16,}(?=/|$)", "/:id", v)  # long codes / uuids
    return _SAFE.sub("", v)[:limit]


def _who(request):
    """(organization_id, user_id, role) from a correctly signed token; an expired one (< 7 days) still counts."""
    header = get_authorization_header(request).split()
    if len(header) != 2 or header[0].lower() != b"bearer":
        return None, None, ""
    try:
        claims = jwt.decode(header[1].decode(), jwt_settings.SIGNING_KEY, algorithms=[jwt_settings.ALGORITHM],
                            options={"verify_exp": False, "verify_aud": False})
    except Exception:
        return None, None, ""
    exp = claims.get("exp")
    if not exp or exp < (timezone.now() - timedelta(days=7)).timestamp():
        return None, None, ""
    if claims.get("customer_id"):
        org_id = Customer.objects.filter(pk=claims["customer_id"]).values_list("organization_id", flat=True).first()
        return org_id, None, "customer"
    uid = claims.get(jwt_settings.USER_ID_CLAIM)
    user = User.objects.filter(pk=uid).only("id", "organization_id", "role").first() if uid else None
    if not user:
        return None, None, ""
    return user.organization_id, user.id, user.role


class IssueIn(serializers.Serializer):
    kind = serializers.ChoiceField(choices=ClientIssue.Kind.choices)
    at = serializers.CharField(max_length=40)
    method = serializers.CharField(max_length=8, required=False, allow_blank=True)
    path = serializers.CharField(max_length=2000, required=False, allow_blank=True)  # cut down below
    page = serializers.CharField(max_length=2000, required=False, allow_blank=True)  # cut down below
    status = serializers.IntegerField(required=False, allow_null=True, min_value=0, max_value=999)
    error = serializers.CharField(max_length=2000, required=False, allow_blank=True)  # cut down below
    ms = serializers.IntegerField(min_value=0, max_value=600_000)
    net = serializers.CharField(max_length=20, required=False, allow_blank=True)
    rtt = serializers.IntegerField(required=False, allow_null=True, min_value=0, max_value=60_000)
    down = serializers.FloatField(required=False, allow_null=True, min_value=0, max_value=10_000)
    online = serializers.BooleanField(required=False, default=True)
    bg = serializers.BooleanField(required=False, default=False)
    v = serializers.CharField(max_length=40, required=False, allow_blank=True)
    device = serializers.CharField(max_length=20, required=False, allow_blank=True)


@api_view(["GET", "POST"])
@authentication_classes([NoAuth])
@permission_classes([AllowAny])
def client_issues(request):
    if request.method == "GET":
        return _summary(request)
    return _report(request)


class _ReportThrottle(SimpleRateThrottle):
    """Per IP, rate from DEFAULT_THROTTLE_RATES["client_issues"] (SimpleRateThrottle reads it at creation;
    ScopedRateThrottle would need a view to find its scope and silently allow everything here)."""

    scope = "client_issues"

    def get_cache_key(self, request, view):
        return self.cache_format % {"scope": self.scope, "ident": self.get_ident(request)}


def _report(request):
    throttle = _ReportThrottle()
    if not throttle.allow_request(request, None):
        return Response({"detail": "Too many reports."}, status=429)
    items = request.data.get("issues") if isinstance(request.data, dict) else None
    if not isinstance(items, list) or not items:
        return Response({"detail": "Send issues: [...]."}, status=400)
    org_id, user_id, role = _who(request)
    now = timezone.now()
    ua = (request.META.get("HTTP_USER_AGENT") or "").lower()
    device = ("android" if "android" in ua else "iphone" if "iphone" in ua else "ipad" if "ipad" in ua
              else "windows" if "windows" in ua else "mac" if "mac os" in ua else "linux" if "linux" in ua else "other")
    rows, skipped = [], 0
    for raw in items[:MAX_PER_POST]:
        s = IssueIn(data=raw if isinstance(raw, dict) else {})
        if not s.is_valid():
            skipped += 1
            continue
        d = s.validated_data
        at = parse_datetime(d["at"]) or now
        if timezone.is_naive(at):
            at = timezone.make_aware(at)
        if not (now - timedelta(days=KEEP_DAYS) <= at <= now + timedelta(minutes=10)):
            at = now  # wrong phone clock: keep the report, use server time
        net = (d.get("net") or "").lower()
        rows.append(ClientIssue(
            occurred_at=at, organization_id=org_id, user_id=user_id, role=role, kind=d["kind"],
            method=m if (m := (d.get("method") or "").strip().upper()) in METHODS else "",
            path=clean_path(d.get("path")), page=clean_path(d.get("page")), status=d.get("status") or None,
            error=re.sub(r"\s+", " ", d.get("error") or "")[:120], duration_ms=d["ms"],
            network=net if net in NETWORKS else "unknown", rtt_ms=d.get("rtt"),
            downlink_mbps=round(d["down"], 2) if d.get("down") is not None else None,
            online=d.get("online", True), background=d.get("bg", False),
            app_version=re.sub(r"[^A-Za-z0-9.\-+_ ]", "", d.get("v") or "")[:40], device=device,
        ))
    ClientIssue.objects.bulk_create(rows)
    if random.random() < 0.05:  # tidy up now and then
        ClientIssue.objects.filter(created_at__lt=now - timedelta(days=KEEP_DAYS)).delete()
    return Response({"saved": len(rows), "skipped": skipped + max(0, len(items) - MAX_PER_POST)}, status=201)


def _summary(request):
    # GET is platform admin only (authentication is done here because POST must work without a login).
    from rest_framework_simplejwt.authentication import JWTAuthentication
    try:
        auth = JWTAuthentication().authenticate(request)
    except Exception:
        auth = None
    if not auth or not auth[0].is_active or auth[0].role != Roles.PLATFORM_ADMIN:
        return Response({"detail": "Only the platform admin can see app health."}, status=403 if auth else 401)
    try:
        days = min(max(int(request.query_params.get("days", 7)), 1), KEEP_DAYS)
    except ValueError:
        days = 7
    qs = ClientIssue.objects.filter(occurred_at__gte=timezone.now() - timedelta(days=days))
    org = request.query_params.get("organization")
    if org and org.isdigit():
        qs = qs.filter(organization_id=int(org))
    kind = request.query_params.get("kind")
    if kind in ClientIssue.Kind.values:
        qs = qs.filter(kind=kind)

    def top(field, n=10):
        return list(qs.values(field).annotate(count=Count("id"), failed=Count("id", filter=Q(kind="failed")))
                    .order_by("-count")[:n])

    hours = [0] * 24
    for t in qs.values_list("occurred_at", flat=True):
        hours[timezone.localtime(t).hour] += 1
    durations = sorted(qs.filter(kind="slow").values_list("duration_ms", flat=True)[:5000])
    latest = list(qs.select_related("organization").values(
        "id", "occurred_at", "kind", "method", "path", "page", "status", "error", "duration_ms", "network",
        "rtt_ms", "online", "background", "app_version", "device", "role", "organization_id",
        "organization__name")[:200])
    return Response({
        "days": days,
        "total": qs.count(),
        "failed": qs.filter(kind="failed").count(),
        "slow": qs.filter(kind="slow").count(),
        "offline": qs.filter(online=False).count(),
        "background": qs.filter(background=True).count(),
        "slow_median_ms": durations[len(durations) // 2] if durations else None,
        "by_page": top("page"), "by_path": top("path"), "by_network": top("network"), "by_error": top("error"),
        "by_device": top("device"), "by_role": top("role"), "by_version": top("app_version", 5),
        "by_operator": list(qs.values("organization_id", "organization__name").annotate(count=Count("id"))
                            .order_by("-count")[:10]),
        "by_hour": hours,
        "latest": latest,
    })

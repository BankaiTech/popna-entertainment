"""
/api/daily-summary            owner / manager: today's numbers live, or a saved day (?date=YYYY-MM-DD)
/api/push/config              any staff: is phone notification set up, and the public key for the browser
/api/push/subscriptions       POST: this browser wants notifications; DELETE: stop
/api/push/test                POST: send "Notifications are on" to my own devices
"""
from datetime import date, timedelta
from urllib.parse import urlparse

from django.conf import settings
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from . import daily_summary, push
from .mixins import require_org
from .models import DailySummary, PushSubscription
from .permissions import Roles, role_in

# The server POSTs to a subscription's endpoint, so only real browser push services are accepted
# (otherwise anyone logged in could make our server call any address).
PUSH_HOSTS = {"fcm.googleapis.com", "updates.push.services.mozilla.com", "web.push.apple.com"}
PUSH_HOST_SUFFIXES = (".push.apple.com", ".notify.windows.com", ".push.services.mozilla.com")


def _push_host_ok(endpoint):
    try:
        u = urlparse(endpoint)
    except ValueError:
        return False
    host = (u.hostname or "").lower()
    return u.scheme == "https" and not u.port and (host in PUSH_HOSTS or host.endswith(PUSH_HOST_SUFFIXES))


@api_view(["GET"])
@permission_classes([role_in(*Roles.OFFICE)])
def summary(request):
    org = require_org(request.user)
    today = timezone.localdate()
    try:
        day = date.fromisoformat(request.query_params.get("date") or today.isoformat())
    except ValueError:
        raise ValidationError({"date": "Use YYYY-MM-DD."})
    if day > today or day < today - timedelta(days=400):
        raise ValidationError({"date": "Choose a day in the last year."})
    saved = DailySummary.objects.filter(organization=org, date=day).first()
    if day == today or saved is None:
        data, live = daily_summary.build(org, day), True
    else:
        data, live = saved.data, False
    recent = list(DailySummary.objects.filter(organization=org, date__gte=today - timedelta(days=7), date__lt=today)
                  .order_by("-date").values_list("date", "data"))
    return Response({
        "summary": data,
        # Live = worked out now. "Cash with staff" is always the amount right now, so for a past day that
        # was never saved it is not that evening's figure.
        "live": live,
        "recent": [{"date": d.isoformat(), "total": x["collected"]["total"], "count": x["collected"]["count"]}
                   for d, x in recent],
    })


@api_view(["GET"])
def push_config(request):
    mine = PushSubscription.objects.filter(user=request.user).count()
    return Response({"enabled": push.enabled(), "public_key": settings.VAPID_PUBLIC_KEY if push.enabled() else "",
                     "devices": mine})


class _SubIn(serializers.Serializer):
    endpoint = serializers.URLField(max_length=1000)
    p256dh = serializers.CharField(max_length=200)
    auth = serializers.CharField(max_length=100)


@api_view(["POST", "DELETE"])
def push_subscriptions(request):
    if request.method == "DELETE":
        endpoint = str(request.data.get("endpoint", ""))[:1000]
        PushSubscription.objects.filter(user=request.user, endpoint=endpoint).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
    if not push.enabled():
        return Response({"detail": "Notifications are not set up on the server yet."}, status=status.HTTP_409_CONFLICT)
    body = request.data if isinstance(request.data, dict) else {}
    keys = body.get("keys") if isinstance(body.get("keys"), dict) else {}
    s = _SubIn(data={"endpoint": body.get("endpoint", ""), "p256dh": keys.get("p256dh", ""), "auth": keys.get("auth", "")})
    s.is_valid(raise_exception=True)
    if not _push_host_ok(s.validated_data["endpoint"]):
        raise ValidationError({"endpoint": "Not a browser push address."})
    # Same phone, different staff member logged in: the newest login gets the notifications.
    sub, _ = PushSubscription.objects.update_or_create(
        endpoint=s.validated_data["endpoint"],
        defaults={"user": request.user, "p256dh": s.validated_data["p256dh"], "auth": s.validated_data["auth"],
                  "user_agent": request.META.get("HTTP_USER_AGENT", "")[:200]})
    return Response({"ok": True}, status=status.HTTP_201_CREATED)


@api_view(["POST"])
def push_test(request):
    home = "/superadmin/signup-requests" if request.user.role == Roles.PLATFORM_ADMIN else "/admin/dashboard"
    sent = push.send_to_users([request.user], title="LCO Desk", body="Notifications are on for this phone.",
                              url=home, tag="test")
    return Response({"sent": sent})

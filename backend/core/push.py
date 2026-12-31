"""
Web Push: phone / browser notifications for LCO Desk staff (Android Chrome, desktop browsers, and iPhone when
LCO Desk is added to the Home Screen, iOS 16.4+). No app store, no paid service: the browser's own push service.

Needs VAPID keys in the server .env (python manage.py vapid_keys). Without them nothing is sent and nothing breaks.
A notification carries only a title, a short line and the page to open; nothing about customers.

The LCO Desk Android app gets the same notifications through Firebase Cloud Messaging (FCM HTTP v1), with the
service-account key in FCM_SERVICE_ACCOUNT_B64. Without it the app gets none; the rest works as before.
"""
import base64
import binascii
import json
import logging
import threading

import requests
from django.conf import settings
from django.utils import timezone

from .models import NativePushToken, PushSubscription

log = logging.getLogger(__name__)
TTL_SECONDS = 12 * 3600  # phone off tonight: still delivered tomorrow morning, not later


def enabled():
    return bool(settings.VAPID_PUBLIC_KEY and settings.VAPID_PRIVATE_KEY)


def send(sub, *, title, body, url="/", tag=""):
    """True if the push service accepted it. A gone subscription is deleted."""
    from pywebpush import WebPushException, webpush

    try:
        webpush(
            subscription_info={"endpoint": sub.endpoint, "keys": {"p256dh": sub.p256dh, "auth": sub.auth}},
            data=json.dumps({"title": title, "body": body, "url": url, "tag": tag}),
            vapid_private_key=settings.VAPID_PRIVATE_KEY,
            vapid_claims={"sub": settings.VAPID_SUBJECT},
            ttl=TTL_SECONDS,
            timeout=10,
        )
    except WebPushException as exc:
        status = getattr(getattr(exc, "response", None), "status_code", None)
        if status in (404, 410):  # uninstalled / permission removed: stop trying
            sub.delete()
        else:
            log.warning("push not sent (%s): %s", status, str(exc)[:200])
        return False
    except Exception as exc:  # noqa: BLE001 - network trouble must not stop the nightly job
        log.warning("push not sent: %s", exc.__class__.__name__)
        return False
    PushSubscription.objects.filter(pk=sub.pk).update(last_sent_at=timezone.now())
    return True


# ---------------- Android app (FCM) ----------------

FCM_SCOPE = "https://www.googleapis.com/auth/firebase.messaging"
_fcm_lock = threading.Lock()
_fcm_creds = None
_fcm_project = None


def _service_account():
    raw = settings.FCM_SERVICE_ACCOUNT_B64
    if not raw:
        return None
    try:
        info = json.loads(base64.b64decode(raw, validate=False).decode("utf-8"))
    except (binascii.Error, UnicodeDecodeError, ValueError):
        log.error("FCM_SERVICE_ACCOUNT_B64 is not base64 of the Firebase JSON key")
        return None
    if not isinstance(info, dict) or info.get("type") != "service_account" or not info.get("project_id"):
        log.error("FCM_SERVICE_ACCOUNT_B64 is not a Firebase service-account key")
        return None
    return info


def native_enabled():
    return _service_account() is not None


def _fcm_access_token():
    """(project_id, OAuth token) for FCM; the token is reused until shortly before it expires."""
    global _fcm_creds, _fcm_project
    from google.auth.transport.requests import Request
    from google.oauth2 import service_account

    with _fcm_lock:
        if _fcm_creds is None:
            info = _service_account()
            if info is None:
                return None, None
            _fcm_creds = service_account.Credentials.from_service_account_info(info, scopes=[FCM_SCOPE])
            _fcm_project = info["project_id"]
        if not _fcm_creds.valid:
            _fcm_creds.refresh(Request())
        return _fcm_project, _fcm_creds.token


def send_native(tok, *, title, body, url="/", tag=""):
    """True if Firebase accepted it. A token Firebase no longer knows is deleted."""
    try:
        project, access = _fcm_access_token()
        if not access:
            return False
        android_notification = {"tag": tag} if tag else {}
        res = requests.post(
            f"https://fcm.googleapis.com/v1/projects/{project}/messages:send",
            headers={"Authorization": f"Bearer {access}"},
            json={"message": {
                "token": tok.token,
                "notification": {"title": title, "body": body},
                # Read by the app when the notification is tapped: which page to open.
                "data": {"url": url or "/", "tag": tag or ""},
                "android": {"priority": "high", "ttl": f"{TTL_SECONDS}s", "notification": android_notification},
            }},
            timeout=10,
        )
    except Exception as exc:  # noqa: BLE001 - network / Google trouble must not stop the nightly job
        log.warning("app push not sent: %s", exc.__class__.__name__)
        return False
    if res.status_code == 200:
        NativePushToken.objects.filter(pk=tok.pk).update(last_sent_at=timezone.now())
        return True
    try:
        err = res.json().get("error", {})
    except ValueError:
        err = {}
    codes = {d.get("errorCode") for d in err.get("details", []) if isinstance(d, dict)}
    if res.status_code == 404 or "UNREGISTERED" in codes or (res.status_code == 400 and "INVALID_ARGUMENT" in codes
                                                              and "token" in str(err.get("message", "")).lower()):
        tok.delete()  # app uninstalled, logged out, or a token that was never valid
    else:
        log.warning("app push not sent (%s): %s", res.status_code, str(err.get("message", ""))[:200])
    return False


def send_to_users(users, **message):
    """Every browser and every app phone of these users. Returns how many accepted it."""
    sent = 0
    if enabled():
        for sub in PushSubscription.objects.filter(user__in=users):
            sent += bool(send(sub, **message))
    if native_enabled():
        for tok in NativePushToken.objects.filter(user__in=users):
            sent += bool(send_native(tok, **message))
    return sent

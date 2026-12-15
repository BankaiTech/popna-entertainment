"""
Web Push: phone / browser notifications for LCO Desk staff (Android Chrome, desktop browsers, and iPhone when
LCO Desk is added to the Home Screen, iOS 16.4+). No app store, no paid service: the browser's own push service.

Needs VAPID keys in the server .env (python manage.py vapid_keys). Without them nothing is sent and nothing breaks.
A notification carries only a title, a short line and the page to open; nothing about customers.
"""
import json
import logging

from django.conf import settings
from django.utils import timezone

from .models import PushSubscription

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


def send_to_users(users, **message):
    if not enabled():
        return 0
    sent = 0
    for sub in PushSubscription.objects.filter(user__in=users):
        sent += bool(send(sub, **message))
    return sent

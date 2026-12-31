"""Phone notification to the app owner (superadmin) when someone fills the public sign-up form.

Uses the same Web Push as the owner's day summary (core/push.py). Sent after the form is saved, in a background
thread, so the person signing up never waits for it. At most SIGNUP_PUSH_PER_HOUR an hour per server process:
a bot flooding the form must not flood the phone.
"""
import logging
import threading

from django.core.cache import cache
from django.db import connections, transaction

log = logging.getLogger(__name__)
SIGNUP_PUSH_PER_HOUR = 30
_RATE_KEY = "signup_push_count"


def _close_thread_connections():
    """The thread's own DB connection: close it, or it stays open after the thread ends (a leak)."""
    connections.close_all()


def _run_in_background(fn):
    threading.Thread(target=fn, daemon=True).start()


def _send(signup_id, again):
    from accounts.models import User
    from core import push
    from core.permissions import Roles

    from .models import SignupRequest

    try:
        req = SignupRequest.objects.filter(pk=signup_id).first()
        if req is None:
            return
        admins = User.objects.filter(role=Roles.PLATFORM_ADMIN, is_active=True)
        if req.kind == SignupRequest.Kind.WEBSITE:
            title = f"{'Website request again' if again else 'New website request'}: {req.business_name or req.name}"
            parts = [req.name, req.city, req.get_website_type_display(), ", ".join(req.needs_display()),
                     req.get_budget_display() if req.budget else ""]
        else:
            title = f"{'Sign-up again' if again else 'New sign-up'}: {req.business_name or req.name}"
            parts = [req.name, req.city, req.get_service_display() if req.service else "",
                     f"{req.get_customer_count_display()} customers" if req.customer_count else ""]
        push.send_to_users(admins, title=title[:100], body=" · ".join(p for p in parts if p)[:180],
                           url="/superadmin/signup-requests", tag=f"signup-{req.id}")
    except Exception:  # a notification must never break anything; Sentry still hears about it
        log.exception("sign-up notification failed")
    finally:
        _close_thread_connections()


def notify(signup, *, again=False):
    """Call inside the request that saved the sign-up."""
    from core import push

    if not push.enabled():
        return
    count = cache.get_or_set(_RATE_KEY, 0, 3600)
    if count >= SIGNUP_PUSH_PER_HOUR:
        return
    try:
        cache.incr(_RATE_KEY)
    except ValueError:
        cache.set(_RATE_KEY, 1, 3600)
    signup_id = signup.pk
    transaction.on_commit(lambda: _run_in_background(lambda: _send(signup_id, again)))

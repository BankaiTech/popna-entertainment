"""Server error alerts (Sentry). Off unless SENTRY_DSN is set in the server .env.

What is sent: the error type, message and stack trace (file + line), the URL path and method.
What is never sent (customer data stays on our side):
  - request bodies, query strings, cookies, Authorization / organization / IP headers
  - local variables of the code (they can hold names, mobile numbers, passwords)
  - the logged-in user (send_default_pii=False)
Only unhandled errors (HTTP 500) and log.exception()/log.error() lines are reported; 4xx are not.
Tracing and Sentry logs are off on purpose: they would carry SQL, URLs and log text with customer data,
cost CPU on the small server and use up the free quota. The error, file and line are enough to fix it.
The same error is sent at most once per 10 minutes per process, so a loop that keeps failing
(e.g. the scheduler every 30 s) cannot use up the free monthly quota.
"""
import time

import sentry_sdk
from sentry_sdk.integrations.django import DjangoIntegration
from sentry_sdk.integrations.logging import LoggingIntegration, ignore_logger

REPEAT_WINDOW_SECONDS = 600
_DROP_HEADERS = {
    "authorization", "cookie", "x-organization-id", "x-forwarded-for", "x-real-ip",
    "cf-connecting-ip", "true-client-ip",
}
_last_sent: dict[str, float] = {}


def _signature(event):
    exc = (event.get("exception") or {}).get("values") or []
    if exc:
        last = exc[-1]
        frames = (last.get("stacktrace") or {}).get("frames") or []
        where = f"{frames[-1].get('module')}:{frames[-1].get('lineno')}" if frames else ""
        return f"{last.get('type')}|{where}"
    log = event.get("logentry") or {}
    return f"log|{event.get('logger')}|{log.get('message') or event.get('message')}"


def before_send(event, hint):
    request = event.get("request")
    if request:
        for key in ("data", "cookies", "query_string", "env"):
            request.pop(key, None)
        headers = request.get("headers") or {}
        request["headers"] = {k: v for k, v in headers.items() if k.lower() not in _DROP_HEADERS}
        if request.get("url"):
            request["url"] = request["url"].split("?", 1)[0]
    event.pop("user", None)

    key = _signature(event)
    now = time.monotonic()
    if now - _last_sent.get(key, -REPEAT_WINDOW_SECONDS) < REPEAT_WINDOW_SECONDS:
        return None
    _last_sent[key] = now
    if len(_last_sent) > 500:  # keep the memory small
        for old in sorted(_last_sent, key=_last_sent.get)[:250]:
            _last_sent.pop(old, None)
    return event


def init_sentry(dsn, environment="production", release=None, transport=None):
    sentry_sdk.init(
        dsn=dsn,
        environment=environment,
        release=release or None,
        integrations=[
            DjangoIntegration(),
            # log.exception()/log.error() become alerts; other log lines are not sent at all.
            LoggingIntegration(level=None, event_level="ERROR"),
        ],
        send_default_pii=False,
        include_local_variables=False,
        max_request_body_size="never",
        traces_sample_rate=None,  # no performance tracing: errors only
        before_send=before_send,
        transport=transport,
        # Setup reviewed against the SDK's checklist; tracing and logs are off on purpose (see top of file).
        _experiments={"agent_setup_complete": True},
    )
    # Scanners asking for our IP or other hosts are blocked by ALLOWED_HOSTS; not worth an alert each.
    ignore_logger("django.security.DisallowedHost")

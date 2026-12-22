"""
WhatsApp Business messages through Meta's Cloud API (graph.facebook.com), no middleman.

Only approved *template* messages can start a chat, so every message here names a template made in
WhatsApp Manager and fills its {{1}}, {{2}} ... with plain text. Meta charges per delivered message
(utility category, about ₹0.115 + GST in India).

WHATSAPP_BACKEND=console (default) only logs; =meta sends for real. The access token lives only in the
server .env. Setup steps: docs/NOTIFICATIONS.md.
"""
import logging
import re

import requests
from django.conf import settings

from .validators import normalize_mobile

log = logging.getLogger(__name__)
TIMEOUT = 15


class WhatsAppError(Exception):
    pass


def enabled():
    return settings.WHATSAPP_BACKEND == "meta" and bool(settings.WHATSAPP_ACCESS_TOKEN
                                                        and settings.WHATSAPP_PHONE_NUMBER_ID)


def wa_number(mobile):
    """10-digit Indian mobile → 91XXXXXXXXXX (what the Cloud API wants), or '' if it isn't one."""
    m = normalize_mobile(mobile or "")
    return f"91{m}" if re.fullmatch(r"[6-9]\d{9}", m) else ""


def clean_param(value):
    """Meta rejects template values with new lines, tabs or more than 4 spaces in a row."""
    text = re.sub(r"\s+", " ", str(value)).strip()
    return (text or "-")[:200]


def _mask(number):
    return f"{number[:4]}******{number[-2:]}" if len(number) > 6 else "***"


def upload_pdf(data, filename):
    """Upload a PDF to Meta (private to our WhatsApp number, kept 30 days). Returns its media id."""
    if settings.WHATSAPP_BACKEND != "meta":
        log.info("WhatsApp (console) PDF %s, %d bytes", filename, len(data))
        return "console-media"
    if not enabled():
        raise WhatsAppError("WHATSAPP_ACCESS_TOKEN / WHATSAPP_PHONE_NUMBER_ID not set")
    url = f"https://graph.facebook.com/{settings.WHATSAPP_API_VERSION}/{settings.WHATSAPP_PHONE_NUMBER_ID}/media"
    try:
        r = requests.post(url, timeout=30, headers={"Authorization": f"Bearer {settings.WHATSAPP_ACCESS_TOKEN}"},
                          data={"messaging_product": "whatsapp", "type": "application/pdf"},
                          files={"file": (filename, data, "application/pdf")})
    except requests.RequestException as e:
        raise WhatsAppError(f"could not reach Meta: {type(e).__name__}") from None
    try:
        body = r.json()
    except ValueError:
        body = {}
    if r.status_code >= 400 or not body.get("id"):
        err = body.get("error") or {}
        raise WhatsAppError(f"Meta refused the PDF ({err.get('code', r.status_code)}): "
                            f"{str(err.get('message') or 'no media id')[:200]}")
    return body["id"]


def send_template(mobile, template, language, params, document=None, track=None):
    """Send one template message. Returns Meta's message id ('console' when not really sending).
    document=(media_id, filename): the template's Document header (PDF receipt).
    track=(organization_id, kind): saved as a WhatsAppDelivery row, so the webhook can say what happened to it.
    Raises WhatsAppError with Meta's reason (never the token) when it is refused."""
    to = wa_number(mobile)
    if not to:
        raise WhatsAppError("not a valid Indian mobile number")
    values = [clean_param(p) for p in params]

    if settings.WHATSAPP_BACKEND != "meta":
        log.info("WhatsApp (console) to %s template=%s/%s params=%s document=%s", _mask(to), template, language,
                 values, document[1] if document else None)
        return "console"
    if not enabled():
        raise WhatsAppError("WHATSAPP_ACCESS_TOKEN / WHATSAPP_PHONE_NUMBER_ID not set")

    url = (f"https://graph.facebook.com/{settings.WHATSAPP_API_VERSION}/"
           f"{settings.WHATSAPP_PHONE_NUMBER_ID}/messages")
    payload = {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": to,
        "type": "template",
        "template": {
            "name": template,
            "language": {"code": language},
            "components": [
                *([{"type": "header", "parameters": [{"type": "document", "document": {
                    "id": document[0], "filename": document[1]}}]}] if document else []),
                {"type": "body", "parameters": [{"type": "text", "text": v} for v in values]},
            ],
        },
    }
    try:
        r = requests.post(url, json=payload, timeout=TIMEOUT,
                          headers={"Authorization": f"Bearer {settings.WHATSAPP_ACCESS_TOKEN}"})
    except requests.RequestException as e:
        raise WhatsAppError(f"could not reach Meta: {type(e).__name__}") from None
    try:
        body = r.json()
    except ValueError:
        body = {}
    if r.status_code >= 400 or "error" in body:
        err = body.get("error") or {}
        detail = (err.get("error_data") or {}).get("details") or err.get("message") or f"HTTP {r.status_code}"
        raise WhatsAppError(f"Meta refused ({err.get('code', r.status_code)}): {str(detail)[:300]}")
    try:
        msg_id = str(body["messages"][0]["id"])
    except (KeyError, IndexError, TypeError):
        raise WhatsAppError("Meta's reply had no message id") from None
    if track:
        _track(msg_id, track, template, language, to)
    return msg_id


def _track(msg_id, track, template, language, to):
    """Remember the message so the webhook can record whether it was delivered. Never stops a send."""
    from .models import WhatsAppDelivery

    org_id, kind = track
    try:
        WhatsAppDelivery.objects.get_or_create(message_id=msg_id[:100], defaults={
            "organization_id": org_id, "kind": kind[:30], "template": template[:60], "language": language[:10],
            "to_last4": to[-4:]})
    except Exception:
        log.exception("could not save WhatsApp delivery row")

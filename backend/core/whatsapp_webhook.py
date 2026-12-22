"""
Meta WhatsApp webhook: what happened to each message after Meta accepted it.

    GET  /api/whatsapp/webhook   Meta checks the URL once (hub.verify_token must match WHATSAPP_WEBHOOK_VERIFY_TOKEN)
    POST /api/whatsapp/webhook   statuses: sent / delivered / read / failed (+ Meta's reason)

Every POST must carry Meta's X-Hub-Signature-256 (HMAC-SHA256 of the raw body with the app secret,
WHATSAPP_APP_SECRET). Anything unsigned or wrongly signed is refused, so nobody else can mark messages as
delivered or failed. Both values live only in the server .env. Setup: docs/NOTIFICATIONS.md.

When a message fails:
  - day summary: the reason is saved on that day's DailySummary and logged as an error (Sentry);
  - customer receipt / reminder: the SMS-log row becomes "failed" with the reason, its SMS credit is given
    back, and for a receipt the normal SMS receipt is sent instead (notifications.services.sms_receipt_instead).
"""
import hashlib
import hmac
import json
import logging

from django.conf import settings
from django.db import transaction
from django.http import HttpResponse, HttpResponseForbidden, JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods

from .models import DailySummary, WhatsAppDelivery

log = logging.getLogger(__name__)

MAX_BODY = 1024 * 1024  # Meta batches are small; refuse anything huge before hashing it

# Status order: a late "sent" must not undo "delivered" (Meta does not promise the order of webhooks).
RANK = {"accepted": 0, "sent": 1, "delivered": 2, "read": 3}

# Meta error codes → what to do, in words the platform admin / operator can act on.
REASONS = {
    131042: "Meta billing problem: add or fix the payment method in WhatsApp Manager",
    131030: "This number is not in the test number's allowed list (use your real business number)",
    131026: "This number is not on WhatsApp or cannot receive this message",
    131047: "More than 24 hours since the customer's last reply (only templates can be sent)",
    131049: "Meta did not deliver it, to limit messages to this person (try again later)",
    131031: "The WhatsApp Business account is locked or restricted",
    131051: "Message type not supported",
    131052: "Meta could not download the PDF",
    131053: "Meta could not use the PDF upload",
    131056: "Too many messages to this number in a short time",
    130429: "Meta rate limit reached",
    130472: "Meta held it back as part of an experiment",
    132000: "Wrong number of template variables",
    132001: "The template or this language version is not approved in Meta",
    132005: "Template text too long after filling the variables",
    132007: "Template content breaks Meta's policy",
    132015: "The template is paused (low quality)",
    132016: "The template is disabled",
    368: "Meta blocked the account for a policy violation",
    190: "The access token expired: make a new permanent token",
}
# Problems with OUR setup (every message fails): these go to Sentry as errors. The rest are about one person.
PLATFORM_CODES = {131042, 131030, 131031, 132000, 132001, 132005, 132007, 132015, 132016, 368, 190, 131053}


def reason(errors):
    """'131042: Meta billing problem ...' from Meta's errors list."""
    err = (errors or [{}])[0] if isinstance(errors, list) else {}
    try:
        code = int(err.get("code"))
    except (TypeError, ValueError):
        code = None
    text = REASONS.get(code) or (err.get("error_data") or {}).get("details") or err.get("title") \
        or err.get("message") or "Meta did not say why"
    return code, (f"{code}: {text}" if code else str(text))[:300]


def valid_signature(body, header):
    secret = settings.WHATSAPP_APP_SECRET
    if not secret or not header or not header.startswith("sha256="):
        return False
    expected = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header[7:])


@csrf_exempt
@require_http_methods(["GET", "POST"])
def webhook(request):
    if request.method == "GET":
        token = settings.WHATSAPP_WEBHOOK_VERIFY_TOKEN
        given = request.GET.get("hub.verify_token", "")
        if request.GET.get("hub.mode") == "subscribe" and token and hmac.compare_digest(given, token):
            return HttpResponse(request.GET.get("hub.challenge", "")[:100], content_type="text/plain")
        return HttpResponseForbidden("no")

    if int(request.META.get("CONTENT_LENGTH") or 0) > MAX_BODY:
        return HttpResponseForbidden("too big")
    body = request.body
    if not valid_signature(body, request.META.get("HTTP_X_HUB_SIGNATURE_256", "")):
        log.warning("WhatsApp webhook: bad or missing signature")
        return HttpResponseForbidden("bad signature")
    try:
        payload = json.loads(body)
    except ValueError:
        return JsonResponse({"ok": True})  # signed but not JSON: nothing to do, don't make Meta retry
    try:
        handle(payload)
    except Exception:
        # Answer 200 anyway: Meta would retry the same batch for days. The error reaches Sentry.
        log.exception("WhatsApp webhook: could not process a batch")
    return JsonResponse({"ok": True})


def handle(payload):
    for entry in payload.get("entry") or []:
        for change in entry.get("changes") or []:
            value = change.get("value") or {}
            if change.get("field") == "message_template_status_update":
                _template_event(value)
                continue
            for st in value.get("statuses") or []:
                apply_status(st)
            # Customers' replies (value["messages"]) are not used yet: nothing to do.


def _template_event(value):
    event = str(value.get("event", "")).upper()
    name, lang = value.get("message_template_name", ""), value.get("message_template_language", "")
    if event in ("REJECTED", "PAUSED", "DISABLED", "FLAGGED"):
        log.error("WhatsApp template %s (%s) is %s: %s", name, lang, event, value.get("reason") or "-")
    else:
        log.info("WhatsApp template %s (%s): %s", name, lang, event)


def apply_status(st):
    msg_id, new = str(st.get("id", ""))[:100], str(st.get("status", "")).lower()
    if not msg_id or new not in (*RANK, "failed"):
        return
    with transaction.atomic():
        row = WhatsAppDelivery.objects.select_for_update().filter(message_id=msg_id).first()
        if row is None:
            return  # not one of ours (or older than 90 days)
        if row.status == "failed" or (new != "failed" and RANK[new] <= RANK.get(row.status, 0)):
            return  # out of order or repeated
        if new == "failed" and row.status in ("delivered", "read"):
            return
        row.status = new
        if new == "failed":
            row.error_code, row.error = reason(st.get("errors"))
        row.save(update_fields=["status", "error_code", "error", "updated_at"])
    if new == "failed":
        _failed(row)


def _failed(row):
    from notifications.models import SmsMessage
    from notifications.services import sms_receipt_instead
    from orgs.billing import release_sms

    level = logging.ERROR if row.error_code in PLATFORM_CODES or row.kind in ("day_summary", "test") \
        else logging.WARNING
    log.log(level, "WhatsApp %s for org %s not delivered: %s", row.kind or "message", row.organization_id, row.error)

    DailySummary.objects.filter(whatsapp_message_id=row.message_id).update(
        whatsapp_error=f"Not delivered. {row.error}"[:300])

    with transaction.atomic():
        msg = (SmsMessage.objects.select_for_update()
               .filter(provider_ref=row.message_id, channel="whatsapp", status=SmsMessage.Status.SENT).first())
        if msg is None:
            return
        charge = msg.billed_as
        msg.status = SmsMessage.Status.FAILED
        msg.last_error = f"WhatsApp not delivered. {row.error}"[:1000]
        msg.billed_as = ""
        msg.save(update_fields=["status", "last_error", "billed_as", "updated_at"])
        release_sms(msg.organization_id, charge)  # a free SMS frees itself: only SENT rows count
    sms_receipt_instead(msg)

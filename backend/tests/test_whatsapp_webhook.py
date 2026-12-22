"""Meta WhatsApp webhook: only Meta (signed) can report statuses; delivered/read/failed are recorded; a failed
customer receipt gives the SMS credit back and sends the SMS receipt instead; a failed day summary keeps the
reason; the platform admin sees it all in App health."""
import hashlib
import hmac
import json
from unittest import mock

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from billing.services import get_or_create_bill, record_payment
from core.models import DailySummary, WhatsAppDelivery
from core.permissions import Roles
from notifications.models import SmsMessage
from notifications.services import process_outbox

from .helpers import client_for, first_of_this_month, make_customer, make_org, make_plans, make_user

SECRET, VERIFY = "app-secret-for-tests", "verify-token-for-tests"
URL = "/api/whatsapp/webhook"


def status_payload(msg_id, status, code=None):
    st = {"id": msg_id, "status": status, "timestamp": "1766400000", "recipient_id": "919000000801"}
    if code:
        st["errors"] = [{"code": code, "title": "Some title", "error_data": {"details": "Meta details"}}]
    return {"object": "whatsapp_business_account", "entry": [{"id": "1", "changes": [
        {"field": "messages", "value": {"messaging_product": "whatsapp", "statuses": [st]}}]}]}


def post(payload, secret=SECRET, signature=None):
    body = json.dumps(payload).encode()
    sig = signature if signature is not None else "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return APIClient().generic("POST", URL, body, content_type="application/json", HTTP_X_HUB_SIGNATURE_256=sig)


class MetaReply:
    status_code = 200

    def __init__(self, msg_id):
        self.msg_id = msg_id

    def json(self):
        return {"messages": [{"id": self.msg_id}]}


@override_settings(WHATSAPP_APP_SECRET=SECRET, WHATSAPP_WEBHOOK_VERIFY_TOKEN=VERIFY, WHATSAPP_BACKEND="meta",
                   WHATSAPP_ACCESS_TOKEN="t", WHATSAPP_PHONE_NUMBER_ID="p")
class WebhookTests(TestCase):
    def setUp(self):
        cache.clear()
        self.org = make_org("WH1", sms_credits=10, whatsapp_customers_enabled=True, customer_whatsapp_enabled=True,
                            require_checkin_for_collection=False, require_gps_for_collection=False)
        self.cable, self.net = make_plans(self.org)
        self.owner = make_user("wh1_owner", Roles.OWNER, self.org)
        self.agent = make_user("wh1_agent", Roles.AGENT, self.org)
        self.cust = make_customer(self.org, self.cable, mobile="9000000801", name="Ravi", stb_number="STB801")
        bill = get_or_create_bill(self.cust, first_of_this_month())
        self.pay = record_payment(user=self.agent, customer=self.cust, amount=bill.balance, method="cash", bill=bill)

    def send_receipt(self, msg_id="wamid.R1"):
        """Send the queued WhatsApp receipt through the real send_template (Meta's HTTP call faked)."""
        with mock.patch("core.whatsapp.requests.post", return_value=MetaReply(msg_id)), \
                mock.patch("core.whatsapp.upload_pdf", return_value="media-1"):
            process_outbox(gateway=mock.Mock())
        return SmsMessage.objects.get(customer=self.cust, channel="whatsapp")

    # ── who can call it ─────────────────────────────────────────────────────────
    def test_verify_handshake(self):
        ok = APIClient().get(URL, {"hub.mode": "subscribe", "hub.verify_token": VERIFY, "hub.challenge": "12345"})
        self.assertEqual((ok.status_code, ok.content), (200, b"12345"))
        bad = APIClient().get(URL, {"hub.mode": "subscribe", "hub.verify_token": "wrong", "hub.challenge": "1"})
        self.assertEqual(bad.status_code, 403)

    @override_settings(WHATSAPP_WEBHOOK_VERIFY_TOKEN="")
    def test_verify_refused_when_not_set_up(self):
        r = APIClient().get(URL, {"hub.mode": "subscribe", "hub.verify_token": "", "hub.challenge": "1"})
        self.assertEqual(r.status_code, 403)

    def test_unsigned_or_wrongly_signed_is_refused_and_changes_nothing(self):
        self.send_receipt()
        self.assertEqual(post(status_payload("wamid.R1", "failed", 131026), signature="").status_code, 403)
        self.assertEqual(post(status_payload("wamid.R1", "failed", 131026), secret="guess").status_code, 403)
        self.assertEqual(post(status_payload("wamid.R1", "failed", 131026), signature="sha256=00").status_code, 403)
        self.assertEqual(WhatsAppDelivery.objects.get().status, "accepted")
        self.assertEqual(SmsMessage.objects.get(channel="whatsapp").status, SmsMessage.Status.SENT)

    @override_settings(WHATSAPP_APP_SECRET="")
    def test_no_app_secret_refuses_everything(self):
        self.assertEqual(post(status_payload("x", "delivered"), secret="").status_code, 403)

    # ── statuses ────────────────────────────────────────────────────────────────
    def test_send_is_tracked_and_moves_forward_only(self):
        self.send_receipt()
        row = WhatsAppDelivery.objects.get()
        self.assertEqual((row.organization_id, row.kind, row.to_last4, row.status),
                         (self.org.id, "payment_receipt", "0801", "accepted"))
        for s in ("delivered", "sent", "read", "delivered"):   # out of order: never goes back
            self.assertEqual(post(status_payload("wamid.R1", s)).status_code, 200)
        row.refresh_from_db()
        self.assertEqual(row.status, "read")
        self.assertEqual(post(status_payload("wamid.R1", "failed", 131026)).status_code, 200)
        row.refresh_from_db()
        self.assertEqual(row.status, "read")                    # a delivered message can't become failed

    def test_unknown_message_ids_are_ignored(self):
        self.assertEqual(post(status_payload("wamid.someone-else", "failed", 131042)).status_code, 200)
        self.assertFalse(WhatsAppDelivery.objects.exists())

    def test_bad_json_and_odd_payloads_still_answer_200(self):
        body = b"not json"
        sig = "sha256=" + hmac.new(SECRET.encode(), body, hashlib.sha256).hexdigest()
        r = APIClient().generic("POST", URL, body, content_type="application/json", HTTP_X_HUB_SIGNATURE_256=sig)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(post({"entry": [{"changes": [{"value": {"statuses": [{"id": 5}]}}]}]}).status_code, 200)

    # ── failures ────────────────────────────────────────────────────────────────
    def test_failed_receipt_gives_credit_back_and_sends_sms_receipt(self):
        msg = self.send_receipt()
        self.assertEqual(msg.status, SmsMessage.Status.SENT)
        charge = msg.billed_as
        self.org.refresh_from_db()
        credits_before = self.org.sms_credits
        self.assertFalse(SmsMessage.objects.filter(customer=self.cust, channel="sms").exists())

        self.assertEqual(post(status_payload("wamid.R1", "failed", 131026)).status_code, 200)
        msg.refresh_from_db()
        self.assertEqual(msg.status, SmsMessage.Status.FAILED)
        self.assertIn("131026: This number is not on WhatsApp", msg.last_error)
        self.assertEqual(msg.billed_as, "")
        self.org.refresh_from_db()
        self.assertEqual(self.org.sms_credits, credits_before + (1 if charge == "credit" else 0))
        sms = SmsMessage.objects.get(customer=self.cust, channel="sms")          # the customer still gets one
        self.assertEqual(sms.kind, SmsMessage.Kind.PAYMENT_RECEIPT)
        self.assertEqual(sms.payment_id, self.pay.id)
        # Meta sends "failed" again: no second SMS, no second refund
        post(status_payload("wamid.R1", "failed", 131026))
        self.assertEqual(SmsMessage.objects.filter(customer=self.cust, channel="sms").count(), 1)
        self.org.refresh_from_db()
        self.assertEqual(self.org.sms_credits, credits_before + (1 if charge == "credit" else 0))

    def test_paid_credit_is_given_back(self):
        from orgs.billing import free_used_this_month

        with mock.patch("orgs.pricing.free_sms_limit_cached", return_value=0):
            msg = self.send_receipt()
        self.assertEqual(msg.billed_as, "credit")
        self.org.refresh_from_db()
        self.assertEqual(self.org.sms_credits, 9)
        post(status_payload("wamid.R1", "failed", 131042))
        self.org.refresh_from_db()
        self.assertEqual(self.org.sms_credits, 10)
        self.assertEqual(free_used_this_month(self.org.id), 0)

    def test_cancelled_payment_gets_no_sms_fallback(self):
        from billing.services import cancel_payment

        self.send_receipt()
        cancel_payment(user=self.owner, payment=self.pay, reason="wrong customer")
        post(status_payload("wamid.R1", "failed", 131026))
        self.assertFalse(SmsMessage.objects.filter(customer=self.cust, channel="sms").exists())

    def test_whatsapp_refused_at_send_time_falls_back_after_last_try(self):
        from core.whatsapp import WhatsAppError

        with override_settings(SMS_MAX_ATTEMPTS=1), \
                mock.patch("core.whatsapp.send_template", side_effect=WhatsAppError("Meta refused (132001): x")), \
                mock.patch("core.whatsapp.upload_pdf", return_value="m"):
            process_outbox(gateway=mock.Mock())
        self.assertEqual(SmsMessage.objects.get(channel="whatsapp").status, SmsMessage.Status.FAILED)
        self.assertTrue(SmsMessage.objects.filter(customer=self.cust, channel="sms").exists())

    def test_failed_day_summary_keeps_the_reason(self):
        from core.daily_summary import build, save, send_whatsapp

        self.org.whatsapp_summary_enabled = True
        self.org.owner_mobile = "9000000899"
        self.org.save()
        today = timezone.localdate()
        data = save(self.org, today)
        with mock.patch("core.whatsapp.requests.post", return_value=MetaReply("wamid.S1")):
            self.assertTrue(send_whatsapp(self.org, today, data))
        self.assertEqual(WhatsAppDelivery.objects.get(message_id="wamid.S1").kind, "day_summary")
        with self.assertLogs("core.whatsapp_webhook", level="ERROR"):      # reaches Sentry
            post(status_payload("wamid.S1", "failed", 131042))
        row = DailySummary.objects.get(organization=self.org, date=today)
        self.assertIn("131042: Meta billing problem", row.whatsapp_error)
        self.assertIsNotNone(row.whatsapp_sent_at)                         # not resent the same night
        self.assertTrue(build(self.org, today))

    def test_template_paused_is_logged_as_error(self):
        payload = {"entry": [{"changes": [{"field": "message_template_status_update", "value": {
            "event": "PAUSED", "message_template_name": "lco_day_summary", "message_template_language": "ta",
            "reason": "LOW_QUALITY"}}]}]}
        with self.assertLogs("core.whatsapp_webhook", level="ERROR") as logs:
            self.assertEqual(post(payload).status_code, 200)
        self.assertIn("PAUSED", logs.output[0])

    # ── who sees it ─────────────────────────────────────────────────────────────
    def test_sms_log_shows_delivery(self):
        self.send_receipt()
        post(status_payload("wamid.R1", "delivered"))
        r = client_for(self.owner).get("/api/sms-logs")
        row = next(x for x in r.json()["results"] if x["channel"] == "whatsapp")
        self.assertEqual(row["delivery"], "delivered")

    def test_platform_admin_report_and_nobody_else(self):
        self.send_receipt()
        post(status_payload("wamid.R1", "failed", 131042))
        admin = make_user("wh_platform", Roles.PLATFORM_ADMIN)
        r = client_for(admin).get("/api/whatsapp/deliveries", {"days": 7})
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertEqual(d["by_status"]["failed"], 1)
        self.assertTrue(d["webhook_ready"])
        self.assertEqual(d["failed"][0]["operator"], self.org.name)
        self.assertEqual(d["failed"][0]["to_last4"], "0801")
        self.assertNotIn("9000000801", json.dumps(d))                  # never the full number
        self.assertEqual(client_for(self.owner).get("/api/whatsapp/deliveries").status_code, 403)
        self.assertEqual(APIClient().get("/api/whatsapp/deliveries").status_code, 401)

    def test_old_rows_are_purged(self):
        from datetime import timedelta

        from core.management.commands.run_scheduler import _purge_locations

        self.send_receipt()
        WhatsAppDelivery.objects.update(created_at=timezone.now() - timedelta(days=91))
        _purge_locations()
        self.assertFalse(WhatsAppDelivery.objects.exists())

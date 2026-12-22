"""8 PM day summary to the operator's owner on WhatsApp (core/whatsapp.py, core/daily_summary.py)."""
from decimal import Decimal
from io import StringIO
from unittest import mock

import requests
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings
from django.utils import timezone

from billing.services import get_or_create_bill, record_payment
from core import daily_summary, whatsapp
from core.models import DailySummary
from core.permissions import Roles

from .helpers import client_for, first_of_this_month, make_customer, make_org, make_plans, make_user

META = dict(WHATSAPP_BACKEND="meta", WHATSAPP_ACCESS_TOKEN="TEST-TOKEN-xyz", WHATSAPP_PHONE_NUMBER_ID="1234567890",
            WHATSAPP_API_VERSION="v26.0", WHATSAPP_SUMMARY_TEMPLATE="lco_day_summary",
            WHATSAPP_SUMMARY_LANGUAGES="ta,en")


def ok_response(msg_id="wamid.ABC"):
    r = mock.Mock(status_code=200)
    r.json.return_value = {"messaging_product": "whatsapp", "messages": [{"id": msg_id}]}
    return r


class HelperTests(TestCase):
    def test_numbers_and_params(self):
        self.assertEqual(whatsapp.wa_number("+91 98765 43210"), "919876543210")
        self.assertEqual(whatsapp.wa_number("12345"), "")
        self.assertEqual(whatsapp.wa_number("5876543210"), "")  # Indian mobiles start 6-9
        self.assertEqual(whatsapp.clean_param("Om\nMuruga\t  Cable     Net"), "Om Muruga Cable Net")
        self.assertEqual(whatsapp.clean_param(""), "-")       # Meta rejects empty values
        self.assertEqual(daily_summary.inr("1234567.50"), "12,34,567.50")
        self.assertEqual(daily_summary.inr("1200.00"), "1,200")
        self.assertEqual(daily_summary.inr("0"), "0")
        self.assertEqual(daily_summary.inr("99999"), "99,999")


@override_settings(**META)
class SummaryWhatsAppTests(TestCase):
    def setUp(self):
        self.org = make_org("WAS", name="Om Muruga\nCable", owner_mobile="9994714707", app_language="ta",
                            whatsapp_summary_enabled=True,
                            require_gps_for_collection=False, require_checkin_for_collection=False)
        cable, _ = make_plans(self.org)
        self.owner = make_user("was_owner", Roles.OWNER, self.org)
        self.agent = make_user("was_agent", Roles.AGENT, self.org)
        c = make_customer(self.org, cable, mobile="9000000001")
        record_payment(user=self.agent, customer=c, amount=Decimal("230"), method="cash",
                       bill=get_or_create_bill(c, first_of_this_month()))
        self.today = timezone.localdate()

    @mock.patch("core.whatsapp.requests.post")
    @mock.patch("core.push.send_to_users", return_value=0)
    def test_nightly_sends_once_with_template(self, _push, post):
        post.return_value = ok_response()
        done = daily_summary.send_nightly(self.today)
        self.assertEqual(done["whatsapp"], 1)

        url = post.call_args.args[0]
        self.assertEqual(url, "https://graph.facebook.com/v26.0/1234567890/messages")
        self.assertEqual(post.call_args.kwargs["headers"], {"Authorization": "Bearer TEST-TOKEN-xyz"})
        body = post.call_args.kwargs["json"]
        self.assertEqual(body["to"], "919994714707")
        self.assertEqual(body["template"]["name"], "lco_day_summary")
        self.assertEqual(body["template"]["language"], {"code": "ta"})
        values = [p["text"] for p in body["template"]["components"][0]["parameters"]]
        self.assertEqual(len(values), 11)
        self.assertEqual(values[0], "Om Muruga Cable")          # new line removed
        self.assertEqual(values[2:5], ["230", "1", "230"])     # collected, receipts, cash
        self.assertEqual(values[7], "230")                     # cash still with the agent
        row = DailySummary.objects.get(organization=self.org, date=self.today)
        self.assertEqual(row.whatsapp_message_id, "wamid.ABC")
        self.assertIsNotNone(row.whatsapp_sent_at)

        # Scheduler restarted / job ran again the same evening: no second message.
        daily_summary.send_nightly(self.today)
        self.assertEqual(post.call_count, 1)

    @mock.patch("core.whatsapp.requests.post")
    @mock.patch("core.push.send_to_users", return_value=0)
    def test_off_by_default_and_suspended_skipped(self, _push, post):
        other = make_org("WAS2", owner_mobile="9876500001")          # switch not turned on
        make_user("was2_owner", Roles.OWNER, other)
        self.org.status = self.org.Status.SUSPENDED
        self.org.save()
        post.return_value = ok_response()
        daily_summary.send_nightly(self.today)
        post.assert_not_called()

    @mock.patch("core.whatsapp.requests.post")
    @mock.patch("core.push.send_to_users", return_value=0)
    def test_refusal_is_logged_without_token_and_others_continue(self, _push, post):
        bad = mock.Mock(status_code=400)
        bad.json.return_value = {"error": {"code": 132001, "message": "Template name does not exist in the translation"}}
        post.return_value = bad
        with self.assertLogs("core.daily_summary", level="ERROR") as logs:
            done = daily_summary.send_nightly(self.today)
        self.assertEqual(done["operators"], 1)
        self.assertEqual(done["whatsapp"], 0)
        self.assertIn("132001", logs.output[0])
        self.assertNotIn("TEST-TOKEN", " ".join(logs.output))
        row = DailySummary.objects.get(organization=self.org, date=self.today)
        self.assertIn("132001", row.whatsapp_error)
        self.assertIsNone(row.whatsapp_sent_at)

    @mock.patch("core.whatsapp.requests.post", side_effect=requests.ConnectionError("boom TEST-TOKEN-xyz"))
    @mock.patch("core.push.send_to_users", return_value=0)
    def test_network_error(self, _push, _post):
        with self.assertLogs("core.daily_summary", level="ERROR") as logs:
            daily_summary.send_nightly(self.today)
        self.assertIn("could not reach Meta", logs.output[0])
        self.assertNotIn("TEST-TOKEN", " ".join(logs.output))

    def test_language_choice(self):
        self.assertEqual(daily_summary.whatsapp_language(self.org), "ta")
        self.owner.language = "en"
        self.owner.save()
        self.assertEqual(daily_summary.whatsapp_language(self.org), "en")
        self.owner.language = "hi"   # no approved Hindi version yet → first listed (Tamil)
        self.owner.save()
        self.assertEqual(daily_summary.whatsapp_language(self.org), "ta")

    @mock.patch("core.whatsapp.requests.post")
    def test_test_command(self, post):
        post.return_value = ok_response("wamid.T")
        out = StringIO()
        call_command("whatsapp_test", "was", stdout=out)
        self.assertIn("******4707", out.getvalue())
        self.assertFalse(DailySummary.objects.filter(organization=self.org, whatsapp_sent_at__isnull=False).exists())
        with self.assertRaises(CommandError):
            call_command("whatsapp_test", "nosuch")

    @override_settings(WHATSAPP_BACKEND="console")
    @mock.patch("core.whatsapp.requests.post")
    def test_console_backend_never_calls_meta(self, post):
        self.assertEqual(whatsapp.send_template("9994714707", "t", "ta", ["a"]), "console")
        post.assert_not_called()

    def test_owner_cannot_switch_it_on(self):
        self.org.whatsapp_summary_enabled = False
        self.org.save()
        api = client_for(self.owner)
        r = api.patch(f"/api/organizations/{self.org.id}", {"whatsapp_summary_enabled": True}, format="json")
        self.org.refresh_from_db()
        self.assertFalse(self.org.whatsapp_summary_enabled, r.status_code)


class SummaryIsFreeTests(TestCase):
    """The 8 PM WhatsApp to the owner is LCO Desk's cost: never the operator's free SMS or credits."""

    @override_settings(WHATSAPP_BACKEND="console")
    def test_no_sms_used(self):
        from django.utils import timezone

        from notifications.models import SmsMessage

        org = make_org("FREE1", owner_mobile="9876512345", whatsapp_summary_enabled=True, sms_credits=5)
        self.assertGreaterEqual(daily_summary.send_nightly(timezone.localdate())["whatsapp"], 1)
        org.refresh_from_db()
        self.assertEqual(org.sms_credits, 5)
        self.assertFalse(SmsMessage.objects.filter(organization=org).exists())

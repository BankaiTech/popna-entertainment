"""Send today's day summary to one operator's owner on WhatsApp now, to check the Meta setup.

    python manage.py whatsapp_test <OPERATOR_CODE> [--wait 60]

Works even if the operator's WhatsApp switch is off, and does not count as the 8 PM message.
Then waits for Meta's webhook to say whether it was delivered (or why not).
"""
import time

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from core.daily_summary import build, whatsapp_language, whatsapp_params
from core.models import WhatsAppDelivery
from core.whatsapp import WhatsAppError, send_template, wa_number
from orgs.models import Organization


class Command(BaseCommand):
    help = "Send today's day summary to an operator's owner on WhatsApp (setup check)."

    def add_arguments(self, parser):
        parser.add_argument("code", help="Operator code, e.g. OMC01")
        parser.add_argument("--wait", type=int, default=60, help="Seconds to wait for Meta's delivery report (0 = don't)")

    def handle(self, *args, code, wait, **opts):
        org = Organization.objects.filter(code__iexact=code).first()
        if not org:
            raise CommandError(f"No operator with code {code}")
        number = wa_number(org.owner_mobile)
        if not number:
            raise CommandError("This operator has no valid owner mobile. Set it in Superadmin → Organizations.")
        today = timezone.localdate()
        lang = whatsapp_language(org)
        try:
            msg_id = send_template(org.owner_mobile, settings.WHATSAPP_SUMMARY_TEMPLATE, lang,
                                   whatsapp_params(org, build(org, today)), track=(org.id, "test"))
        except WhatsAppError as e:
            raise CommandError(str(e)) from None
        self.stdout.write(f"Meta accepted it for +{number[:2]} ******{number[-4:]} (language {lang}).")
        if msg_id == "console" or wait <= 0:
            self.stdout.write("Check that phone's WhatsApp.")
            return
        if not (settings.WHATSAPP_APP_SECRET and settings.WHATSAPP_WEBHOOK_VERIFY_TOKEN):
            self.stdout.write(self.style.WARNING(
                "The webhook is not set up (WHATSAPP_APP_SECRET / WHATSAPP_WEBHOOK_VERIFY_TOKEN), so Meta cannot "
                "tell us if it was delivered. Check the phone."))
            return
        self.stdout.write(f"Waiting up to {wait} s for Meta's delivery report ...")
        status, error, end = "accepted", "", time.monotonic() + wait
        while time.monotonic() < end:
            row = WhatsAppDelivery.objects.filter(message_id=msg_id).values("status", "error").first() or {}
            status, error = row.get("status", "accepted"), row.get("error", "")
            if status in ("delivered", "read", "failed"):
                break
            time.sleep(2)
        if status in ("delivered", "read"):
            self.stdout.write(self.style.SUCCESS(f"Delivered ({status}). WhatsApp works."))
        elif status == "failed":
            raise CommandError(f"Not delivered: {error}")
        else:
            self.stdout.write(self.style.WARNING(
                f"No report from Meta yet (last: {status}). If this keeps happening, the webhook is not reaching "
                "the server: check the callback URL and that 'messages' is subscribed in Meta."))

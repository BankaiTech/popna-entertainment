"""Send today's day summary to one operator's owner on WhatsApp now, to check the Meta setup.

    python manage.py whatsapp_test <OPERATOR_CODE>

Works even if the operator's WhatsApp switch is off, and does not count as the 8 PM message.
"""
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from core.daily_summary import build, send_whatsapp, whatsapp_language
from core.whatsapp import WhatsAppError, wa_number
from orgs.models import Organization


class Command(BaseCommand):
    help = "Send today's day summary to an operator's owner on WhatsApp (setup check)."

    def add_arguments(self, parser):
        parser.add_argument("code", help="Operator code, e.g. OMC01")

    def handle(self, *args, code, **opts):
        org = Organization.objects.filter(code__iexact=code).first()
        if not org:
            raise CommandError(f"No operator with code {code}")
        number = wa_number(org.owner_mobile)
        if not number:
            raise CommandError("This operator has no valid owner mobile. Set it in Superadmin → Organizations.")
        today = timezone.localdate()
        try:
            send_whatsapp(org, today, build(org, today), force=True)
        except WhatsAppError as e:
            raise CommandError(str(e)) from None
        self.stdout.write(self.style.SUCCESS(
            f"Sent to +{number[:2]} ******{number[-4:]} (language {whatsapp_language(org)}). "
            "Check that phone's WhatsApp."))

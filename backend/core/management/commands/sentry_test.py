"""Send one test alert to Sentry, to prove SENTRY_DSN works:  python manage.py sentry_test"""
import sentry_sdk
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Send a test error to Sentry (needs SENTRY_DSN in .env)."

    def handle(self, *args, **opts):
        if not settings.SENTRY_DSN:
            raise CommandError("SENTRY_DSN is empty in .env, so Sentry is off.")
        try:
            raise RuntimeError("LCO Desk Sentry test: ignore this (sent by manage.py sentry_test)")
        except RuntimeError as exc:
            event_id = sentry_sdk.capture_exception(exc)
        sentry_sdk.flush(timeout=10)
        if not event_id:
            raise CommandError("Not sent. Check SENTRY_DSN, and that the server can reach sentry.io.")
        self.stdout.write(self.style.SUCCESS(f"Sent. Look for it in Sentry -> Issues (event {event_id})."))

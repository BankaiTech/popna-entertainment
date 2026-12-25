"""
One long-running process instead of cron/Celery/Redis (cheapest setup):
  - every 30s: send pending SMS
  - daily jobs at the times in settings, each at most once per day (JobRun table)
"""
import logging
import time as systime
from datetime import datetime

import requests
from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import IntegrityError, close_old_connections, transaction
from django.utils import timezone

from billing.services import generate_bills, generate_internet_renewals, month_start
from core.models import JobRun
from notifications.services import process_outbox, queue_due_reminders
from orgs.billing import reconcile_online_payments
from billing.online import reconcile as reconcile_customer_payments
from core.daily_summary import send_nightly

log = logging.getLogger("scheduler")


def _purge_locations():
    from django.core.management import call_command

    call_command("purge_old_locations")
    from datetime import timedelta

    from core.models import WhatsAppDelivery

    WhatsAppDelivery.objects.filter(created_at__lt=timezone.now() - timedelta(days=90)).delete()
    from orgs.self_signup import delete_unpaid_signups

    deleted = delete_unpaid_signups()
    return f"ok, {deleted} unpaid sign-ups deleted" if deleted else "ok"


def daily_jobs():
    return [
        ("generate_bills", settings.SCHEDULE_GENERATE_BILLS_AT,
         # Every day from the billing day on (not only on that day): if the server was down on the 1st,
         # or customers were added later in the month, their bills are still made. Safe to rerun.
         lambda today: today.day >= settings.BILL_GENERATION_DAY,
         lambda today: generate_bills(month_start(today))),
        ("internet_renewals", settings.SCHEDULE_GENERATE_BILLS_AT, None,
         lambda today: generate_internet_renewals(today)),
        ("due_reminders", settings.SCHEDULE_DUE_REMINDERS_AT, None, lambda today: queue_due_reminders(today)),
        ("purge_locations", settings.SCHEDULE_PURGE_LOCATIONS_AT, None, lambda today: _purge_locations()),
        # Owner / manager: end-of-day numbers in the app + phone notification (core/daily_summary.py).
        ("owner_summary", settings.SCHEDULE_OWNER_SUMMARY_AT, None, lambda today: send_nightly(today)),
        # Broadband customers: WhatsApp a few days before a pack ends, with their pay link.
        ("customer_whatsapp_reminders", settings.SCHEDULE_CUSTOMER_REMINDERS_AT, None,
         lambda today: _customer_reminders(today)),
    ]


def _customer_reminders(today):
    from notifications.customer_whatsapp import queue_renew_reminders

    return queue_renew_reminders(today)


HEARTBEAT_EVERY_SECONDS = 300


def heartbeat(cycle_ok):
    """Tell healthchecks.io the scheduler is alive (SCHEDULER_HEALTHCHECK_URL). A missed ping = email alert.
    A failed cycle pings /fail. Never raises: monitoring must not stop the scheduler."""
    url = settings.SCHEDULER_HEALTHCHECK_URL
    if not url:
        return False
    try:
        requests.get(url if cycle_ok else f"{url.rstrip('/')}/fail", timeout=5)
        return True
    except requests.RequestException:
        log.warning("scheduler heartbeat could not be sent")
        return False


def run_due_daily_jobs(now=None):
    now = now or timezone.localtime()
    today = now.date()
    ran = []
    for name, at, condition, func in daily_jobs():
        due_time = datetime.strptime(at, "%H:%M").time()
        if now.time() < due_time or (condition and not condition(today)):
            continue
        try:
            with transaction.atomic():
                job = JobRun.objects.create(name=name, run_date=today)
        except IntegrityError:
            continue  # already ran today
        try:
            result = func(today)
            job.result = {"result": str(result)}
        except Exception as exc:  # keep the scheduler alive; the error is visible in admin
            log.exception("job %s failed", name)
            job.result = {"error": str(exc)[:500]}
        job.finished_at = timezone.now()
        job.save(update_fields=["result", "finished_at"])
        ran.append(name)
    return ran


class Command(BaseCommand):
    help = "Run the background scheduler (SMS sending + daily jobs)."

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true", help="Run one cycle and exit (for testing)")
        parser.add_argument("--interval", type=int, default=30)

    def handle(self, *args, **opts):
        log.info("scheduler started")
        last_reconcile = 0.0
        last_heartbeat = -HEARTBEAT_EVERY_SECONDS
        failed_since_ping = False
        while True:
            close_old_connections()
            cycle_ok = True
            try:
                ran = run_due_daily_jobs()
                if ran:
                    log.info("daily jobs ran: %s", ran)
                result = process_outbox()
                if result["sent"] or result["failed"]:
                    log.info("sms outbox: %s", result)
                # Every 5 minutes: ask Cashfree / PayU about online payments we never heard back on.
                if systime.monotonic() - last_reconcile >= 300:
                    last_reconcile = systime.monotonic()
                    done = reconcile_online_payments()
                    if done["checked"]:
                        log.info("online payments re-checked: %s", done)
                    # Customers paying operators by QR sticker (billing/online.py).
                    done = reconcile_customer_payments()
                    if done["checked"] or done["expired"]:
                        log.info("customer online payments re-checked: %s", done)
            except Exception:
                cycle_ok = False
                log.exception("scheduler cycle failed")
            # Every 5 minutes: "alive", or "failed" if any cycle since the last ping failed.
            failed_since_ping = failed_since_ping or not cycle_ok
            if systime.monotonic() - last_heartbeat >= HEARTBEAT_EVERY_SECONDS:
                heartbeat(not failed_since_ping)
                last_heartbeat = systime.monotonic()
                failed_since_ping = False
            if opts["once"]:
                break
            systime.sleep(opts["interval"])

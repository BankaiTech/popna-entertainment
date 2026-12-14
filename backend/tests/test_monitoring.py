"""Monitoring: Sentry error alerts never carry customer data and can't flood the quota; /api/health
checks the database; the scheduler heartbeat reports alive / failed and never breaks the scheduler."""
import logging
from io import StringIO
from unittest import mock

import requests
import sentry_sdk
from django.core.management import CommandError, call_command
from django.http import HttpResponse
from django.test import Client, SimpleTestCase, TestCase, override_settings
from django.urls import path
from sentry_sdk.transport import Transport

from core import sentry as core_sentry
from core.management.commands import run_scheduler


class CaptureTransport(Transport):
    def __init__(self, options=None):
        super().__init__(options)
        self.events = []

    def capture_envelope(self, envelope):
        for item in envelope.items:
            if item.type == "event":
                self.events.append(item.payload.json)


MOBILE = "98765" + "43210"  # built at runtime so it is not in the source lines Sentry shows


def boom(request):
    mobile = MOBILE  # a local variable that must not reach Sentry
    raise ValueError(f"boom while saving {len(mobile)}")


def other_boom(request):
    raise KeyError("other")


def fine(request):
    return HttpResponse("ok")


urlpatterns = [path("boom", boom), path("other", other_boom), path("fine", fine)]


@override_settings(ROOT_URLCONF=__name__, ALLOWED_HOSTS=["testserver"])
class SentryTests(SimpleTestCase):
    def setUp(self):
        core_sentry._last_sent.clear()
        core_sentry.init_sentry("https://public@example.invalid/1", environment="test", transport=CaptureTransport)
        self.transport = sentry_sdk.get_client().transport
        self.client = Client(raise_request_exception=False)

    def tearDown(self):
        sentry_sdk.get_client().close()
        sentry_sdk.init()  # back to "off" for the other tests
        core_sentry._last_sent.clear()

    def events(self):
        sentry_sdk.flush()
        return self.transport.events

    def test_500_is_reported_without_customer_data(self):
        r = self.client.post(f"/boom?search={MOBILE}", data={"name": "Ra" + "vi", "mobile": MOBILE},
                             HTTP_AUTHORIZATION="Bearer " + "secret-" + "token", HTTP_X_ORGANIZATION_ID="7",
                             HTTP_COOKIE="sessionid=abc", HTTP_X_FORWARDED_FOR="1.2.3.4")
        self.assertEqual(r.status_code, 500)
        [event] = self.events()
        self.assertEqual(event["exception"]["values"][-1]["type"], "ValueError")
        req = event["request"]
        for key in ("data", "cookies", "query_string", "env"):
            self.assertNotIn(key, req)
        self.assertNotIn("?", req.get("url", ""))
        lowered = {k.lower() for k in req.get("headers", {})}
        self.assertFalse(lowered & {"authorization", "cookie", "x-organization-id", "x-forwarded-for"})
        self.assertNotIn("user", event)
        for frame in event["exception"]["values"][-1]["stacktrace"]["frames"]:
            self.assertNotIn("vars", frame)
        self.assertNotIn(MOBILE, str(event))
        self.assertNotIn("secret-" + "token", str(event))
        self.assertNotIn("Ra" + "vi", str(event))

    def test_scrubber_on_a_full_request(self):
        # What gunicorn's WSGI request looks like in production (the test client skips the WSGI layer).
        event = {"exception": {"values": [{"type": "ValueError", "stacktrace": {"frames": [
                     {"module": "billing.views", "lineno": 10}]}}]},
                 "user": {"id": 5, "ip_address": "1.2.3.4"},
                 "request": {"url": f"https://api.lcodesk.in/api/contacts?search={MOBILE}", "method": "GET",
                             "query_string": f"search={MOBILE}", "data": {"mobile": MOBILE},
                             "cookies": {"sessionid": "x"}, "env": {"REMOTE_ADDR": "1.2.3.4"},
                             "headers": {"Authorization": "Bearer t", "X-Organization-Id": "7",
                                         "Cf-Connecting-Ip": "1.2.3.4", "X-Forwarded-For": "1.2.3.4",
                                         "User-Agent": "Mozilla/5.0", "Host": "api.lcodesk.in"}}}
        out = core_sentry.before_send(event, {})
        self.assertEqual(out["request"], {"url": "https://api.lcodesk.in/api/contacts", "method": "GET",
                                          "headers": {"User-Agent": "Mozilla/5.0", "Host": "api.lcodesk.in"}})
        self.assertNotIn("user", out)

    def test_same_error_sent_once_per_window_other_errors_still_sent(self):
        for _ in range(5):
            self.client.get("/boom")
        self.client.get("/other")
        types = [e["exception"]["values"][-1]["type"] for e in self.events()]
        self.assertEqual(sorted(types), ["KeyError", "ValueError"])

    def test_log_exception_is_reported_info_is_not(self):
        log = logging.getLogger("scheduler")
        log.info("sms outbox: sent 3 to %s", MOBILE)
        try:
            raise RuntimeError("job generate_bills failed")
        except RuntimeError:
            log.exception("job %s failed", "generate_bills")
        [event] = self.events()
        self.assertEqual(event["logger"], "scheduler")
        self.assertNotIn(MOBILE, str(event))  # info lines are not even breadcrumbs

    def test_ok_requests_404_and_bad_host_are_not_reported(self):
        self.assertEqual(self.client.get("/fine").status_code, 200)
        self.assertEqual(self.client.get("/missing").status_code, 404)
        self.assertEqual(self.client.get("/fine", HTTP_HOST="evil.example").status_code, 400)
        self.assertEqual(self.events(), [])


class SentryOffTests(SimpleTestCase):
    def test_off_without_dsn(self):
        self.assertFalse(sentry_sdk.get_client().is_active())

    @override_settings(SENTRY_DSN="")
    def test_sentry_test_command_explains_when_off(self):
        with self.assertRaises(CommandError):
            call_command("sentry_test", stdout=StringIO())


class HealthTests(TestCase):
    def test_ok_when_database_answers(self):
        r = Client().get("/api/health")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json(), {"status": "ok"})

    def test_503_without_details_when_database_down(self):
        broken = mock.MagicMock()
        broken.cursor.side_effect = Exception("could not connect to server: password=hunter2")
        with mock.patch("core.views.connection", broken), self.assertLogs("core.views", "ERROR"):
            r = Client().get("/api/health")
        self.assertEqual(r.status_code, 503)
        self.assertEqual(r.json(), {"status": "error"})


class SchedulerHeartbeatTests(TestCase):
    @override_settings(SCHEDULER_HEALTHCHECK_URL="")
    def test_no_url_no_request(self):
        with mock.patch.object(run_scheduler.requests, "get") as get:
            self.assertFalse(run_scheduler.heartbeat(True))
        get.assert_not_called()

    @override_settings(SCHEDULER_HEALTHCHECK_URL="https://hc-ping.com/abc")
    def test_alive_and_failed_pings(self):
        with mock.patch.object(run_scheduler.requests, "get") as get:
            run_scheduler.heartbeat(True)
            run_scheduler.heartbeat(False)
        self.assertEqual([c.args[0] for c in get.call_args_list],
                         ["https://hc-ping.com/abc", "https://hc-ping.com/abc/fail"])

    @override_settings(SCHEDULER_HEALTHCHECK_URL="https://hc-ping.com/abc")
    def test_network_error_never_stops_the_scheduler(self):
        with mock.patch.object(run_scheduler.requests, "get", side_effect=requests.ConnectionError("down")):
            self.assertFalse(run_scheduler.heartbeat(True))

    # close_old_connections() at the start of a cycle would close the test's own DB transaction on Postgres.
    @override_settings(SCHEDULER_HEALTHCHECK_URL="https://hc-ping.com/abc")
    @mock.patch.object(run_scheduler, "close_old_connections")
    def test_one_scheduler_cycle_pings_alive(self, _close):
        with mock.patch.object(run_scheduler.requests, "get") as get:
            call_command("run_scheduler", "--once", stdout=StringIO())
        get.assert_called_once_with("https://hc-ping.com/abc", timeout=5)

    @override_settings(SCHEDULER_HEALTHCHECK_URL="https://hc-ping.com/abc")
    @mock.patch.object(run_scheduler, "close_old_connections")
    def test_failed_cycle_pings_fail(self, _close):
        with mock.patch.object(run_scheduler.requests, "get") as get, \
                mock.patch.object(run_scheduler, "process_outbox", side_effect=RuntimeError("db down")), \
                self.assertLogs("scheduler", "ERROR"):
            call_command("run_scheduler", "--once", stdout=StringIO())
        get.assert_called_once_with("https://hc-ping.com/abc/fail", timeout=5)

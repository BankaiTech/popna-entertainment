"""Superadmin gets a phone notification for each sign-up (orgs/signup_notify.py)."""
from unittest import mock

from django.core.cache import cache
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from core.models import PushSubscription
from core.permissions import Roles
from orgs import signup_notify

from .helpers import make_org, make_user
from .test_daily_summary import VAPID
from .test_signup_requests import FORM


def inline(fn):  # run the "background" job straight away in tests
    fn()


@override_settings(**VAPID)
@mock.patch("orgs.signup_notify._run_in_background", inline)
@mock.patch("orgs.signup_notify._close_thread_connections", lambda: None)  # a real thread closes its own
class SignupNotifyTests(TestCase):
    def setUp(self):
        cache.clear()
        self.public = APIClient()
        self.admin = make_user("plat", Roles.PLATFORM_ADMIN)
        org = make_org("SN1")
        self.owner = make_user("sn_owner", Roles.OWNER, org=org)
        for i, u in enumerate((self.admin, self.owner)):
            PushSubscription.objects.create(user=u, endpoint=f"https://fcm.googleapis.com/fcm/send/x{i}",
                                            p256dh="k", auth="a")

    def post(self, data=FORM):
        with self.captureOnCommitCallbacks(execute=True):
            return self.public.post("/api/signup-requests", data, format="json")

    @mock.patch("core.push.send", return_value=True)
    def test_new_signup_notifies_only_the_superadmin(self, send):
        self.assertEqual(self.post().status_code, 201)
        self.assertEqual(send.call_count, 1)
        sub = send.call_args.args[0]
        self.assertEqual(sub.user, self.admin)                         # not the operator owner
        msg = send.call_args.kwargs
        self.assertEqual(msg["title"], "New sign-up: Sri Murugan Cable")
        self.assertIn("Murugan", msg["body"])
        self.assertIn("Madurai", msg["body"])
        self.assertIn("500 - 2,000 customers", msg["body"])
        self.assertEqual(msg["url"], "/superadmin/signup-requests")

        self.post()                                                   # same mobile again
        self.assertEqual(send.call_args.kwargs["title"], "Sign-up again: Sri Murugan Cable")

    @mock.patch("core.push.send", return_value=True)
    def test_bot_trap_and_bad_form_do_not_notify(self, send):
        self.post({**FORM, "website": "http://spam"})
        self.post({**FORM, "mobile": "123"})
        send.assert_not_called()

    @mock.patch("core.push.send", return_value=True)
    def test_hourly_cap(self, send):
        cache.set(signup_notify._RATE_KEY, signup_notify.SIGNUP_PUSH_PER_HOUR, 3600)
        self.assertEqual(self.post().status_code, 201)               # the sign-up is still saved
        send.assert_not_called()

    @mock.patch("core.push.send", side_effect=RuntimeError("push service down"))
    def test_push_failure_never_breaks_the_form(self, _send):
        with self.assertLogs("orgs.signup_notify", level="ERROR"):
            r = self.post()
        self.assertEqual(r.status_code, 201)

    @override_settings(VAPID_PUBLIC_KEY="", VAPID_PRIVATE_KEY="")
    @mock.patch("core.push.send", return_value=True)
    def test_off_without_keys(self, send):
        self.post()
        send.assert_not_called()


from django.test import TransactionTestCase  # noqa: E402


@override_settings(**VAPID)
class SignupNotifyRealThreadTests(TransactionTestCase):
    """The real path: after the commit, a separate thread with its own DB connection sends the push."""

    def test_background_thread_sends(self):
        import threading
        cache.clear()
        admin = make_user("plat2", Roles.PLATFORM_ADMIN)
        PushSubscription.objects.create(user=admin, endpoint="https://fcm.googleapis.com/fcm/send/real",
                                        p256dh="k", auth="a")
        started = []
        real = signup_notify._run_in_background

        def run(fn):
            t = threading.Thread(target=fn)
            started.append(t)
            t.start()

        with mock.patch("orgs.signup_notify._run_in_background", run), \
                mock.patch("core.push.send", return_value=True) as send:
            r = APIClient().post("/api/signup-requests", FORM, format="json")
            for t in started:
                t.join(10)
        self.assertEqual(r.status_code, 201)
        self.assertEqual(len(started), 1)
        self.assertEqual(send.call_count, 1)
        self.assertIs(real, signup_notify._run_in_background)

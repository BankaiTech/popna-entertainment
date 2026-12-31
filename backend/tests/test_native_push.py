"""Android app notifications: FCM tokens (core/summary_views.py) and sending (core/push.py)."""
import base64
import json
from unittest import mock

from django.test import TestCase, override_settings

from core import push
from core.models import NativePushToken
from core.permissions import Roles

from .helpers import client_for, make_org, make_user

KEY = base64.b64encode(json.dumps({
    "type": "service_account", "project_id": "lcodesk-test", "client_email": "x@lcodesk-test.iam.gserviceaccount.com",
    "private_key": "not-used-in-tests", "token_uri": "https://oauth2.googleapis.com/token",
}).encode()).decode()
TOKEN = "fGx1_abc:APA91b" + "Q" * 140
URL = "/api/push/native-tokens"


def fcm_reply(status, body=None):
    r = mock.Mock(status_code=status)
    r.json.return_value = body or {}
    return r


@override_settings(FCM_SERVICE_ACCOUNT_B64=KEY)
class NativeTokenApiTests(TestCase):
    def setUp(self):
        self.org = make_org("NPT")
        self.owner = make_user("npt_owner", Roles.OWNER, self.org)
        self.agent = make_user("npt_agent", Roles.AGENT, self.org)

    def test_save_and_reassign_and_delete(self):
        r = client_for(self.owner).post(URL, {"token": TOKEN, "app_version": "2.0.0"}, format="json")
        self.assertEqual(r.status_code, 201)
        t = NativePushToken.objects.get()
        self.assertEqual((t.user, t.platform, t.app_version), (self.owner, "android", "2.0.0"))
        # Another staff member logs in on the same phone: the notifications follow the newest login.
        client_for(self.agent).post(URL, {"token": TOKEN}, format="json")
        self.assertEqual(NativePushToken.objects.get().user, self.agent)
        # Someone else's token can't be deleted.
        client_for(self.owner).delete(URL, {"token": TOKEN}, format="json")
        self.assertEqual(NativePushToken.objects.count(), 1)
        r = client_for(self.agent).delete(URL, {"token": TOKEN}, format="json")
        self.assertEqual(r.status_code, 204)
        self.assertFalse(NativePushToken.objects.exists())

    def test_rejects_junk(self):
        for bad in ["", "short", "has spaces " + "x" * 30, "<script>" + "x" * 30]:
            r = client_for(self.owner).post(URL, {"token": bad}, format="json")
            self.assertEqual(r.status_code, 400, bad)
        self.assertFalse(NativePushToken.objects.exists())

    def test_needs_login(self):
        from rest_framework.test import APIClient

        self.assertIn(APIClient().post(URL, {"token": TOKEN}, format="json").status_code, (401, 403))

    def test_config_says_app_push_is_on(self):
        r = client_for(self.owner).get("/api/push/config")
        self.assertTrue(r.json()["native_enabled"])

    @override_settings(FCM_SERVICE_ACCOUNT_B64="")
    def test_off_without_key(self):
        r = client_for(self.owner).post(URL, {"token": TOKEN}, format="json")
        self.assertEqual(r.status_code, 409)
        self.assertFalse(client_for(self.owner).get("/api/push/config").json()["native_enabled"])

    @override_settings(FCM_SERVICE_ACCOUNT_B64="bm90IGpzb24=")  # base64 of "not json"
    def test_bad_key_is_off_not_a_crash(self):
        self.assertFalse(push.native_enabled())
        self.assertEqual(push.send_to_users([self.owner], title="t", body="b"), 0)


@override_settings(FCM_SERVICE_ACCOUNT_B64=KEY, VAPID_PUBLIC_KEY="", VAPID_PRIVATE_KEY="")
class NativeSendTests(TestCase):
    def setUp(self):
        self.org = make_org("NPS")
        self.owner = make_user("nps_owner", Roles.OWNER, self.org)
        self.tok = NativePushToken.objects.create(user=self.owner, token=TOKEN)
        patcher = mock.patch.object(push, "_fcm_access_token", return_value=("lcodesk-test", "ya29.test"))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_sends_title_body_and_page(self):
        with mock.patch.object(push.requests, "post", return_value=fcm_reply(200, {"name": "m/1"})) as post:
            sent = push.send_to_users([self.owner], title="LCO Desk", body="₹690 collected today",
                                      url="/admin/dashboard", tag="summary")
        self.assertEqual(sent, 1)
        url = post.call_args.args[0]
        self.assertEqual(url, "https://fcm.googleapis.com/v1/projects/lcodesk-test/messages:send")
        self.assertEqual(post.call_args.kwargs["headers"]["Authorization"], "Bearer ya29.test")
        msg = post.call_args.kwargs["json"]["message"]
        self.assertEqual(msg["token"], TOKEN)
        self.assertEqual(msg["notification"], {"title": "LCO Desk", "body": "₹690 collected today"})
        self.assertEqual(msg["data"], {"url": "/admin/dashboard", "tag": "summary"})
        self.tok.refresh_from_db()
        self.assertIsNotNone(self.tok.last_sent_at)

    def test_uninstalled_app_token_is_dropped(self):
        body = {"error": {"code": 404, "message": "Requested entity was not found.", "status": "NOT_FOUND",
                          "details": [{"@type": "type.googleapis.com/google.firebase.fcm.v1.FcmError",
                                       "errorCode": "UNREGISTERED"}]}}
        with mock.patch.object(push.requests, "post", return_value=fcm_reply(404, body)):
            self.assertEqual(push.send_to_users([self.owner], title="t", body="b"), 0)
        self.assertFalse(NativePushToken.objects.exists())

    def test_google_down_keeps_token_and_does_not_raise(self):
        with mock.patch.object(push.requests, "post", return_value=fcm_reply(503, {"error": {"message": "busy"}})):
            self.assertEqual(push.send_to_users([self.owner], title="t", body="b"), 0)
        with mock.patch.object(push.requests, "post", side_effect=ConnectionError("down")):
            self.assertEqual(push.send_to_users([self.owner], title="t", body="b"), 0)
        self.assertTrue(NativePushToken.objects.exists())

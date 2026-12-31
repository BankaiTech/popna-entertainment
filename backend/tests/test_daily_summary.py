"""Owner's end-of-day summary (core/daily_summary.py) and phone notifications (core/push.py)."""
import json
from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.test import TestCase, override_settings
from django.utils import timezone

from billing.models import CashHandover, Payment
from billing.services import cancel_payment, get_or_create_bill, record_payment
from complaints.models import Complaint
from core import daily_summary
from core.models import DailySummary, PushSubscription
from core.permissions import Roles

from .helpers import client_for, first_of_this_month, make_customer, make_org, make_plans, make_user

VAPID = dict(VAPID_PUBLIC_KEY="BPUBLICKEY", VAPID_PRIVATE_KEY="private-key", VAPID_SUBJECT="mailto:t@lcodesk.in")
FCM = "https://fcm.googleapis.com/fcm/send/abc123"


class SummaryTests(TestCase):
    def setUp(self):
        self.org = make_org("SUM", require_gps_for_collection=False, require_checkin_for_collection=False)
        self.cable, _ = make_plans(self.org)
        self.owner = make_user("sum_owner", Roles.OWNER, self.org)
        self.manager = make_user("sum_mgr", Roles.MANAGER, self.org)
        self.agent = make_user("sum_agent", Roles.AGENT, self.org, name="Kumar")
        self.custs = [make_customer(self.org, self.cable, mobile=f"90000000{i:02d}", name=f"Cust {i}") for i in range(4)]
        self.bills = [get_or_create_bill(c, first_of_this_month()) for c in self.custs]  # 230 each
        self.today = timezone.localdate()

    def pay(self, i, user, method="cash", amount="230"):
        return record_payment(user=user, customer=self.custs[i], amount=Decimal(amount), method=method,
                              bill=self.bills[i])

    def test_numbers(self):
        self.pay(0, self.agent)                       # cash by agent
        self.pay(1, self.owner, "upi")                # UPI by owner
        self.pay(2, None, "online")                   # customer paid online
        p = self.pay(3, self.agent, amount="100")     # part payment, then cancelled
        cancel_payment(user=self.owner, payment=p, reason="wrong customer")
        CashHandover.objects.create(organization=self.org, agent=self.agent, amount=Decimal("50"),
                                    received_by=self.owner)
        Complaint.objects.create(organization=self.org, ticket_no="T1", customer=self.custs[0])

        d = daily_summary.build(self.org, self.today)
        self.assertEqual(d["collected"], {"total": "690.00", "count": 3, "cash": "230.00", "upi": "230.00",
                                          "online": "230.00", "other": "0.00"})
        staff = {(r["name"], r["online"]): r["total"] for r in d["by_staff"]}
        self.assertEqual(staff[("Kumar", False)], "230.00")
        self.assertEqual(staff[(None, True)], "230.00")
        self.assertEqual(d["cancelled"], {"count": 1, "total": "100.00"})
        self.assertEqual(d["cash_with_staff"]["total"], "180.00")  # 230 collected - 50 handed over
        self.assertEqual(d["cash_with_staff"]["rows"], [{"name": "Kumar", "in_hand": "180.00"}])
        self.assertEqual(d["month"]["bills"], 4)
        self.assertEqual(d["month"]["pending_count"], 1)
        self.assertEqual(d["month"]["pending_amount"], "230.00")
        self.assertEqual(d["month"]["collected"], "690.00")
        self.assertEqual(d["complaints_open"], 1)
        title, body = daily_summary.notification_text(d)
        self.assertEqual(title, "Today: ₹690 collected (3)")
        self.assertIn("Cash with staff ₹180", body)
        self.assertIn("1 still to pay ₹230", body)
        self.assertIn("1 receipt(s) cancelled", body)
        self.assertNotIn("Cust", title + body)  # no customer details in a notification

    def test_api_today_live_past_saved_and_roles(self):
        self.pay(0, self.agent)
        api = client_for(self.owner)
        r = api.get("/api/daily-summary").json()
        self.assertTrue(r["live"])
        self.assertEqual(r["summary"]["collected"]["total"], "230.00")
        yesterday = self.today - timedelta(days=1)
        DailySummary.objects.create(organization=self.org, date=yesterday,
                                    data={"collected": {"total": "999.00", "count": 9}, "date": yesterday.isoformat()})
        r = api.get(f"/api/daily-summary?date={yesterday}").json()
        self.assertFalse(r["live"])
        self.assertEqual(r["summary"]["collected"]["total"], "999.00")
        self.assertEqual(r["recent"], [{"date": yesterday.isoformat(), "total": "999.00", "count": 9}])
        self.assertEqual(api.get("/api/daily-summary?date=2026-13-40").status_code, 400)
        self.assertEqual(api.get(f"/api/daily-summary?date={self.today + timedelta(days=1)}").status_code, 400)
        self.assertEqual(client_for(self.manager).get("/api/daily-summary").status_code, 200)
        self.assertEqual(client_for(self.agent).get("/api/daily-summary").status_code, 403)
        # Another operator's saved day is not visible.
        other = make_org("SUM2")
        DailySummary.objects.create(organization=other, date=yesterday, data={"collected": {"total": "1.00", "count": 1}})
        self.assertEqual(api.get(f"/api/daily-summary?date={yesterday}").json()["summary"]["collected"]["total"], "999.00")

    @override_settings(**VAPID)
    def test_nightly_saves_and_notifies_office_only(self):
        self.pay(0, self.agent)
        for u, end in ((self.owner, "o"), (self.manager, "m"), (self.agent, "a")):
            PushSubscription.objects.create(user=u, endpoint=f"{FCM}{end}", p256dh="k", auth="a")
        with mock.patch("pywebpush.webpush") as wp:
            done = daily_summary.send_nightly(self.today)
        self.assertEqual(done["notified"], 2)
        sent_to = sorted(c.kwargs["subscription_info"]["endpoint"][-1] for c in wp.call_args_list)
        self.assertEqual(sent_to, ["m", "o"])
        payload = json.loads(wp.call_args_list[0].kwargs["data"])
        self.assertEqual(payload["title"], "Today: ₹230 collected (1)")
        self.assertEqual(payload["url"], f"/admin/dashboard?summary={self.today}")
        self.assertTrue(DailySummary.objects.filter(organization=self.org, date=self.today).exists())
        # Runs again (server restart): updates the same day, no duplicate.
        with mock.patch("pywebpush.webpush"):
            daily_summary.send_nightly(self.today)
        self.assertEqual(DailySummary.objects.filter(organization=self.org, date=self.today).count(), 1)

    @override_settings(**VAPID)
    def test_gone_subscription_is_deleted_and_errors_dont_stop_the_job(self):
        from pywebpush import WebPushException

        PushSubscription.objects.create(user=self.owner, endpoint=f"{FCM}gone", p256dh="k", auth="a")
        PushSubscription.objects.create(user=self.manager, endpoint=f"{FCM}down", p256dh="k", auth="a")

        def fake(**kw):
            resp = mock.Mock(status_code=410 if kw["subscription_info"]["endpoint"].endswith("gone") else 500)
            raise WebPushException("x", response=resp)

        with mock.patch("pywebpush.webpush", side_effect=fake):
            done = daily_summary.send_nightly(self.today)
        self.assertEqual(done["notified"], 0)
        self.assertFalse(PushSubscription.objects.filter(endpoint=f"{FCM}gone").exists())
        self.assertTrue(PushSubscription.objects.filter(endpoint=f"{FCM}down").exists())

    def test_no_vapid_keys_means_no_push_but_summary_saved(self):
        PushSubscription.objects.create(user=self.owner, endpoint=f"{FCM}x", p256dh="k", auth="a")
        with mock.patch("pywebpush.webpush") as wp:
            done = daily_summary.send_nightly(self.today)
        wp.assert_not_called()
        self.assertEqual(done, {"operators": 1, "notified": 0, "whatsapp": 0})


class PushSubscriptionTests(TestCase):
    def setUp(self):
        self.org = make_org("PSH")
        self.owner = make_user("psh_owner", Roles.OWNER, self.org)
        self.agent = make_user("psh_agent", Roles.AGENT, self.org)

    def sub(self, user, endpoint):
        return client_for(user).post("/api/push/subscriptions",
                                     {"endpoint": endpoint, "keys": {"p256dh": "BKEY", "auth": "AUTH"}}, format="json")

    def test_off_without_keys(self):
        self.assertEqual(client_for(self.owner).get("/api/push/config").json()["enabled"], False)
        self.assertEqual(self.sub(self.owner, FCM).status_code, 409)

    @override_settings(**VAPID)
    def test_only_real_push_services_are_accepted(self):
        for bad in ("http://fcm.googleapis.com/fcm/send/x", "https://127.0.0.1/x", "https://evil.com/x",
                    "https://fcm.googleapis.com.evil.com/x", "https://fcm.googleapis.com:8443/x",
                    "https://169.254.169.254/latest/meta-data", "file:///etc/passwd"):
            self.assertEqual(self.sub(self.owner, bad).status_code, 400, bad)
        for good in (FCM, "https://web.push.apple.com/QGuQ", "https://updates.push.services.mozilla.com/wpush/v2/x",
                     "https://db5p.notify.windows.com/w/?token=x"):
            self.assertEqual(self.sub(self.owner, good).status_code, 201, good)
        self.assertEqual(PushSubscription.objects.count(), 4)

    @override_settings(**VAPID)
    def test_shared_phone_goes_to_latest_login_and_delete(self):
        self.sub(self.owner, FCM)
        self.sub(self.agent, FCM)
        self.assertEqual(PushSubscription.objects.get().user, self.agent)
        cfg = client_for(self.agent).get("/api/push/config").json()
        self.assertEqual(cfg, {"enabled": True, "public_key": "BPUBLICKEY", "native_enabled": False, "devices": 1})
        client_for(self.owner).delete("/api/push/subscriptions", {"endpoint": FCM}, format="json")
        self.assertEqual(PushSubscription.objects.count(), 1)  # not the owner's any more: untouched
        client_for(self.agent).delete("/api/push/subscriptions", {"endpoint": FCM}, format="json")
        self.assertEqual(PushSubscription.objects.count(), 0)

    @override_settings(**VAPID)
    def test_test_push_goes_to_my_devices_only(self):
        self.sub(self.owner, FCM + "o")
        self.sub(self.agent, FCM + "a")
        with mock.patch("pywebpush.webpush") as wp:
            r = client_for(self.agent).post("/api/push/test")
        self.assertEqual(r.json(), {"sent": 1})
        self.assertTrue(wp.call_args.kwargs["subscription_info"]["endpoint"].endswith("a"))

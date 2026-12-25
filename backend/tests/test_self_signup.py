"""Self sign-up: the form makes the operator + owner login, LOCKED until the first plan payment; a confirmed
online payment switches it on; one account per mobile; bots get nothing; unpaid accounts go after 7 days."""
import json
from datetime import timedelta
from unittest import mock

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import User
from orgs.models import Organization, PlatformPayment, SignupRequest
from orgs.self_signup import delete_unpaid_signups, new_code

URL = "/api/signup/account"
KEYS = dict(CASHFREE_APP_ID="TEST_APP", CASHFREE_SECRET_KEY="TEST_SECRET", CASHFREE_ENV="sandbox")
FORM = {"name": "Ramesh Kumar", "mobile": "98400 12345", "email": "ramesh@example.com",
        "business_name": "Shree Shyam Fiber Net", "city": "Lucknow", "service": "internet",
        "customer_count": "under_500", "language": "hi", "password": "Fiber#Net2026"}


class FakeResp:
    def __init__(self, status, data):
        self.status_code, self._data, self.content = status, data, json.dumps(data).encode()

    def json(self):
        return self._data


class SelfSignupTests(TestCase):
    def setUp(self):
        cache.clear()

    def signup(self, **changes):
        return APIClient().post(URL, {**FORM, **changes}, format="json")

    def login(self, username="9840012345", password=FORM["password"]):
        c = APIClient()
        r = c.post("/api/auth/login", {"username": username, "password": password}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        c.credentials(HTTP_AUTHORIZATION=f"Bearer {r.json()['access']}")
        return c, r.json()

    def test_creates_locked_account_and_owner_login(self):
        r = self.signup()
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(r.json()["username"], "9840012345")
        org = Organization.objects.get(owner_mobile="9840012345")
        self.assertEqual((org.name, org.code, org.app_language, org.status), ("Shree Shyam Fiber Net", "SHREE01", "hi", "active"))
        self.assertTrue(org.awaiting_first_payment)
        self.assertEqual(org.subscription_state(), "expired")
        owner = User.objects.get(username="9840012345")
        self.assertEqual((owner.role, owner.organization_id, owner.name), ("owner", org.id, "Ramesh Kumar"))
        self.assertNotIn("Fiber#Net2026", r.content.decode())
        self.assertEqual(SignupRequest.objects.get(mobile="9840012345").status, "new")   # you can follow up

        c, _ = self.login()
        me = c.get("/api/auth/me").json()
        self.assertTrue(me["subscription"]["awaiting_first_payment"])
        blocked = c.get("/api/contacts")
        self.assertEqual(blocked.status_code, 403)
        self.assertEqual(blocked.json()["code"], "subscription_expired")
        self.assertTrue(blocked.json()["awaiting_first_payment"])
        self.assertIn("Choose a plan", blocked.json()["detail"])

    def test_one_account_per_mobile_and_strong_password(self):
        self.assertEqual(self.signup().status_code, 201)
        again = self.signup(business_name="Another Net")
        self.assertEqual(again.status_code, 400)
        self.assertIn("already has an LCO Desk account", again.content.decode())
        cache.clear()
        weak = self.signup(mobile="9840012346", password="12345678")
        self.assertEqual(weak.status_code, 400)
        self.assertIn("password", weak.json())
        self.assertEqual(Organization.objects.count(), 1)

    def test_bot_trap_saves_nothing(self):
        r = self.signup(website="http://spam.example")
        self.assertEqual(r.status_code, 201)
        self.assertFalse(Organization.objects.exists())
        self.assertFalse(User.objects.filter(username="9840012345").exists())

    def test_codes_are_unique_and_never_demo(self):
        Organization.objects.create(name="x", code="SHREE01")
        self.assertEqual(new_code("Shree Shyam"), "SHREE02")
        self.assertEqual(new_code("Demo Cable"), "LCOC01")
        self.assertEqual(new_code("123 !!"), "LCO01")

    @override_settings(**KEYS)
    def test_paid_online_switches_it_on(self):
        self.signup()
        org = Organization.objects.get(owner_mobile="9840012345")
        c, _ = self.login()
        with override_settings(CASHFREE_SANDBOX_ORG_IDS={org.id}), \
                mock.patch("orgs.cashfree.requests.post",
                           return_value=FakeResp(200, {"payment_session_id": "s1", "order_status": "ACTIVE"})):
            r = c.post("/api/platform-payments/checkout", {"kind": "renewal", "quantity": 1, "plan_customers": 500,
                                                           "gateway": "cashfree"}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        amount = PlatformPayment.objects.get().amount
        with override_settings(CASHFREE_SANDBOX_ORG_IDS={org.id}), \
                mock.patch("orgs.cashfree.requests.get",
                           return_value=FakeResp(200, {"order_status": "PAID", "order_amount": float(amount)})):
            v = c.post("/api/platform-payments/verify", {"order_id": r.json()["order_id"]}, format="json")
        self.assertEqual(v.json()["status"], "approved")
        org.refresh_from_db()
        self.assertFalse(org.awaiting_first_payment)
        self.assertEqual(org.subscription_state(), "active")
        self.assertGreater(org.subscription_end, timezone.localdate() + timedelta(days=27))
        self.assertEqual(c.get("/api/contacts").status_code, 200)
        self.assertEqual(SignupRequest.objects.get(mobile="9840012345").status, "joined")

    def test_unpaid_accounts_are_deleted_after_7_days(self):
        self.signup()
        cache.clear()
        self.signup(mobile="9840012399")
        old = timezone.now() - timedelta(days=8)
        Organization.objects.update(created_at=old)
        waiting = Organization.objects.get(owner_mobile="9840012399")
        PlatformPayment.objects.create(organization=waiting, kind="renewal", quantity=1, amount=499, rate=499,
                                       status=PlatformPayment.Status.PENDING)   # UPI waiting for your check: kept
        paid = Organization.objects.create(name="Paid", code="PAID01", subscription_end=timezone.localdate())
        Organization.objects.filter(pk=paid.pk).update(created_at=old)

        self.assertEqual(delete_unpaid_signups(), 1)
        self.assertFalse(Organization.objects.filter(owner_mobile="9840012345").exists())
        self.assertFalse(User.objects.filter(username="9840012345").exists())
        self.assertTrue(Organization.objects.filter(pk=waiting.pk).exists())
        self.assertTrue(Organization.objects.filter(pk=paid.pk).exists())
        self.assertIn("deleted", SignupRequest.objects.get(mobile="9840012345").notes)

    def test_new_accounts_younger_than_7_days_stay(self):
        self.signup()
        self.assertEqual(delete_unpaid_signups(), 0)

"""Delete an operator account from inside the app (store rule): only the owner can ask, with password + operator
code; can cancel; only the platform admin completes it, which clears data, disables every login and suspends."""
from django.core.cache import cache
from django.test import TestCase

from core.permissions import Roles
from customers.models import Customer
from orgs.models import AccountDeletionRequest, Organization

from .helpers import client_for, make_customer, make_org, make_plans, make_user

URL = "/api/account/deletion"


class AccountDeletionTests(TestCase):
    def setUp(self):
        cache.clear()
        self.org = make_org("DEL1", owner_mobile="9000000777", gstin="33ABCDE1234F1Z5")
        self.cable, _ = make_plans(self.org)
        self.owner = make_user("del1_owner", Roles.OWNER, self.org)
        self.owner.set_password("Owner#Pass123")
        self.owner.save()
        self.agent = make_user("del1_agent", Roles.AGENT, self.org)
        self.manager = make_user("del1_manager", Roles.MANAGER, self.org)
        make_customer(self.org, self.cable, mobile="9000000701", name="Ravi", stb_number="STB701")
        self.other = make_org("DEL2")
        make_customer(self.other, make_plans(self.other)[0], mobile="9000000702", name="Other", stb_number="STB702")
        self.admin = make_user("del_platform", Roles.PLATFORM_ADMIN)

    def ask(self, user=None, **data):
        body = {"password": "Owner#Pass123", "confirm": "DEL1", "reason": "Closing the business", **data}
        return client_for(user or self.owner).post(URL, body, format="json")

    def test_only_owner_can_ask(self):
        for u in (self.agent, self.manager, self.admin):
            self.assertEqual(client_for(u).get(URL).status_code, 403)
            self.assertEqual(self.ask(u).status_code, 403)

    def test_needs_password_and_code(self):
        self.assertIn("password", self.ask(password="wrong").json())
        self.assertIn("confirm", self.ask(confirm="DEL2").json())
        self.assertFalse(AccountDeletionRequest.objects.exists())

    def test_ask_is_idempotent_and_can_be_cancelled(self):
        r = self.ask()
        self.assertEqual(r.status_code, 201)
        self.assertEqual(r.json()["request"]["status"], "pending")
        self.ask()
        self.assertEqual(AccountDeletionRequest.objects.count(), 1)
        self.assertEqual(client_for(self.owner).get(URL).json()["request"]["reason"], "Closing the business")
        self.assertEqual(client_for(self.owner).delete(URL).status_code, 200)
        self.assertIsNone(client_for(self.owner).get(URL).json()["request"])
        self.assertEqual(AccountDeletionRequest.objects.get().status, "cancelled")
        self.assertEqual(client_for(self.owner).delete(URL).status_code, 404)

    def test_platform_admin_completes_it(self):
        rid = self.ask().json()["request"]["id"]
        listing = client_for(self.admin).get("/api/platform/deletion-requests").json()
        self.assertEqual(listing["pending"], 1)
        self.assertEqual(listing["results"][0]["org_code"], "DEL1")
        done_url = f"/api/platform/deletion-requests/{rid}/complete"
        self.assertEqual(client_for(self.owner).post(done_url, {"confirm": "DEL1"}, format="json").status_code, 403)
        self.assertIn("confirm", client_for(self.admin).post(done_url, {"confirm": "X"}, format="json").json())

        refresh = client_for(self.owner).post("/api/auth/login", {"username": "del1_owner", "password": "Owner#Pass123"},
                                              format="json")
        r = client_for(self.admin).post(done_url, {"confirm": "del1"}, format="json")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["request"]["status"], "done")

        self.org.refresh_from_db()
        self.assertEqual(self.org.status, Organization.Status.SUSPENDED)
        self.assertEqual((self.org.owner_mobile, self.org.gstin), ("", ""))
        self.assertFalse(Customer.objects.filter(organization=self.org).exists())
        self.assertTrue(Customer.objects.filter(organization=self.other).exists())      # nobody else touched
        for u in (self.owner, self.agent, self.manager):
            u.refresh_from_db()
            self.assertFalse(u.is_active)
            self.assertFalse(u.has_usable_password())
        if refresh.status_code == 200 and "refresh" in refresh.json():
            again = client_for(None).post("/api/auth/refresh", {"refresh": refresh.json()["refresh"]}, format="json")
            self.assertNotEqual(again.status_code, 200)
        # can't complete twice
        self.assertEqual(client_for(self.admin).post(done_url, {"confirm": "DEL1"}, format="json").status_code, 404)

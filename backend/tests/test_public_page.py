"""Public business page lcodesk.in/o/<code> (orgs/public_page.py): only when switched on, no customer data."""
from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient

from core.permissions import Roles

from .helpers import client_for, make_customer, make_org, make_plans, make_user


class PublicPageTests(TestCase):
    def setUp(self):
        cache.clear()
        self.org = make_org("OMMCN", legal_name="RAMU RAJINIKANTH", business_address="12 Main Road, Chengalpattu",
                            contact_phone="9994714707", contact_email="owner@example.com", gstin="")
        cable, internet = make_plans(self.org)
        internet.is_active = False
        internet.save()
        make_customer(self.org, cable, name="Secret Customer", mobile="9123456789")
        self.owner = make_user("pp_owner", Roles.OWNER, self.org)
        self.web = APIClient()

    def test_off_by_default(self):
        self.assertEqual(self.web.get("/api/operators/OMMCN/page").status_code, 404)

    def test_on_shows_business_details_only(self):
        self.org.public_page_enabled = True
        self.org.save()
        r = self.web.get("/api/operators/ommcn/page")  # any case
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertEqual((d["legal_name"], d["phone"], d["email"]), ("RAMU RAJINIKANTH", "9994714707", "owner@example.com"))
        self.assertEqual(d["address"], "12 Main Road, Chengalpattu")
        self.assertEqual(d["services"], ["cable"])
        self.assertEqual(len(d["plans"]), 1)  # inactive plan hidden
        self.assertNotIn("Secret Customer", r.content.decode())
        self.assertNotIn("9123456789", r.content.decode())

    def test_suspended_operator_hidden(self):
        self.org.public_page_enabled = True
        self.org.status = self.org.Status.SUSPENDED if hasattr(self.org.Status, "SUSPENDED") else "suspended"
        self.org.save()
        self.assertEqual(self.web.get("/api/operators/OMMCN/page").status_code, 404)

    def test_owner_cannot_switch_it_on(self):
        client_for(self.owner).patch(f"/api/organizations/{self.org.id}",
                                     {"public_page_enabled": True, "legal_name": "X"}, format="json")
        self.org.refresh_from_db()
        self.assertFalse(self.org.public_page_enabled)
        self.assertEqual(self.org.legal_name, "RAMU RAJINIKANTH")

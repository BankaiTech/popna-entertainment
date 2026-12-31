"""Website revamp / new website / app requests from the services page (same table as LCO Desk sign-ups)."""
from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient

from core.permissions import Roles
from orgs.models import SignupRequest

from .helpers import client_for, make_user

WEB = {
    "kind": "website", "website_type": "revamp", "name": "Kumar", "mobile": "98400 55555",
    "business_name": "Kumar Textiles", "city": "Salem", "site_url": "www.kumartextiles.in",
    "needs": ["design", "payments", "design"], "budget": "15k_30k", "timeline": "month", "message": "Old site is slow",
    "language": "ta",
}
CABLE = {"name": "Kumar", "mobile": "9840055555", "business_name": "Kumar Cable", "city": "Salem",
         "service": "cable", "customer_count": "under_500"}


class WebsiteRequestTests(TestCase):
    def setUp(self):
        cache.clear()
        self.public = APIClient()
        self.admin = client_for(make_user("platform", Roles.PLATFORM_ADMIN))

    def test_saves_website_request_with_details(self):
        r = self.public.post("/api/signup-requests", WEB, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(r.json(), {"ok": True})
        s = SignupRequest.objects.get()
        self.assertEqual((s.kind, s.website_type, s.site_url, s.needs, s.budget, s.timeline),
                         ("website", "revamp", "www.kumartextiles.in", "design,payments", "15k_30k", "month"))
        self.assertEqual(s.needs_display(), ["New look and design", "Online payments"])
        self.assertEqual(s.customer_count, "")

    def test_type_required_and_bad_values_rejected(self):
        r = self.public.post("/api/signup-requests", {**WEB, "website_type": ""}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("website_type", r.json())
        r = self.public.post("/api/signup-requests", {**WEB, "needs": ["hack"]}, format="json")
        self.assertEqual(r.status_code, 400)
        r = self.public.post("/api/signup-requests", {**WEB, "site_url": "<script>"}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(SignupRequest.objects.count(), 0)

    def test_website_request_does_not_overwrite_cable_signup_from_same_mobile(self):
        self.public.post("/api/signup-requests", CABLE, format="json")
        self.public.post("/api/signup-requests", WEB, format="json")
        self.assertEqual(SignupRequest.objects.filter(kind="lco_desk").count(), 1)
        self.assertEqual(SignupRequest.objects.filter(kind="website").count(), 1)
        self.assertEqual(SignupRequest.objects.get(kind="lco_desk").business_name, "Kumar Cable")
        # Same website request again: one row, counted twice
        self.public.post("/api/signup-requests", WEB, format="json")
        self.assertEqual(SignupRequest.objects.get(kind="website").submit_count, 2)

    def test_cable_signup_ignores_website_fields(self):
        self.public.post("/api/signup-requests", {**CABLE, "site_url": "x.in", "budget": "over_75k"}, format="json")
        s = SignupRequest.objects.get()
        self.assertEqual((s.kind, s.site_url, s.budget), ("lco_desk", "", ""))

    def test_admin_lists_by_kind_and_summary_counts(self):
        self.public.post("/api/signup-requests", CABLE, format="json")
        self.public.post("/api/signup-requests", WEB, format="json")
        r = self.admin.get("/api/signup-requests?kind=website")
        rows = r.json()["results"] if isinstance(r.json(), dict) else r.json()
        self.assertEqual([x["businessName"] if "businessName" in x else x["business_name"] for x in rows], ["Kumar Textiles"])
        row = rows[0]
        self.assertEqual(row.get("needsDisplay", row.get("needs_display")), ["New look and design", "Online payments"])
        s = self.admin.get("/api/signup-requests/summary").json()
        self.assertEqual((s["new"], s.get("newLcoDesk", s.get("new_lco_desk")), s.get("newWebsite", s.get("new_website"))), (2, 1, 1))

    def test_public_cannot_list(self):
        self.public.post("/api/signup-requests", WEB, format="json")
        self.assertIn(self.public.get("/api/signup-requests?kind=website").status_code, (401, 403))

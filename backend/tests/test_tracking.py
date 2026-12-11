from datetime import timedelta

from django.test import TestCase
from django.utils import timezone

from core.permissions import Roles
from tracking.models import LocationPing

from .helpers import client_for, make_org, make_user

GPS = {"latitude": 12.6919, "longitude": 79.9765, "accuracy": 20}


class TrackingTests(TestCase):
    def setUp(self):
        self.org = make_org("TRK")
        self.agent = make_user("agent", Roles.AGENT, self.org, name="Selvi")
        self.owner = make_user("owner", Roles.OWNER, self.org)

    def test_no_location_recorded_when_off_duty(self):
        res = client_for(self.agent).post("/api/tracking/ping", GPS, format="json")
        self.assertEqual(res.status_code, 409)
        self.assertEqual(LocationPing.objects.count(), 0)

    def test_duty_flow_and_live_map(self):
        c = client_for(self.agent)
        self.assertEqual(c.post("/api/tracking/check-in", GPS, format="json").status_code, 201)
        self.assertEqual(c.post("/api/tracking/check-in", GPS, format="json").status_code, 200)  # idempotent
        # A ping right after check-in is ignored (too soon), a later one is stored.
        self.assertEqual(c.post("/api/tracking/ping", GPS, format="json").status_code, 200)
        LocationPing.objects.update(recorded_at=timezone.now() - timedelta(minutes=3))
        self.assertEqual(c.post("/api/tracking/ping", {**GPS, "latitude": 12.7}, format="json").status_code, 201)
        live = client_for(self.owner).get("/api/tracking/live").json()["agents"]
        self.assertEqual(len(live), 1)
        self.assertEqual(live[0]["name"], "Selvi")
        self.assertAlmostEqual(live[0]["latitude"], 12.7)
        route = client_for(self.owner).get(f"/api/tracking/route?user_id={self.agent.id}").json()
        self.assertEqual(len(route["points"]), 2)
        self.assertEqual(c.post("/api/tracking/check-out", GPS, format="json").status_code, 200)
        self.assertEqual(client_for(self.owner).get("/api/tracking/live").json()["agents"], [])

    def test_agents_cannot_view_live_map_and_owner_cannot_check_in(self):
        self.assertEqual(client_for(self.agent).get("/api/tracking/live").status_code, 403)
        self.assertEqual(client_for(self.owner).post("/api/tracking/check-in", GPS, format="json").status_code, 403)

    def test_invalid_coordinates_rejected(self):
        res = client_for(self.agent).post("/api/tracking/check-in", {"latitude": 200, "longitude": 1}, format="json")
        self.assertEqual(res.status_code, 400)

    def test_tracking_disabled(self):
        self.org.tracking_enabled = False
        self.org.save()
        self.assertEqual(client_for(self.agent).post("/api/tracking/check-in", GPS, format="json").status_code, 403)


class DutyRequiredFlagTests(TestCase):
    """The Collect screen asks to start duty only when the operator requires it."""

    def setUp(self):
        self.org = make_org("DRQ")
        self.agent = make_user("drq_agent", Roles.AGENT, self.org)

    def status(self):
        return client_for(self.agent).get("/api/tracking/status").json()

    def test_required_follows_operator_settings(self):
        for tracking, need, expected in ((True, True, True), (True, False, False), (False, True, False)):
            self.org.tracking_enabled, self.org.require_checkin_for_collection = tracking, need
            self.org.save()
            s = self.status()
            self.assertEqual((s["tracking_enabled"], s["required"]), (tracking, expected), (tracking, need))

    def test_check_in_then_status_is_on_duty_and_collect_is_allowed(self):
        self.org.tracking_enabled = self.org.require_checkin_for_collection = True
        self.org.save()
        self.assertFalse(self.status()["on_duty"])
        self.assertEqual(client_for(self.agent).post("/api/tracking/check-in", GPS, format="json").status_code, 201)
        self.assertTrue(self.status()["on_duty"])

    def test_office_roles_cannot_read_field_duty_status(self):
        owner = make_user("drq_owner", Roles.OWNER, self.org)
        self.assertEqual(client_for(owner).get("/api/tracking/status").status_code, 403)

"""Modems / ONUs: given free or on rent, taken back good or faulty, held by staff, MAC, full history; live status
from the operator's connector (own token, never a login), matched to customers, offline when missing."""
import json
from datetime import timedelta

from django.core.cache import cache
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from core.permissions import Roles
from inventory.models import StockItem, StockUnit, Supplier
from network.models import DeviceState, NetworkConnector

from .helpers import client_for, make_customer, make_org, make_plans, make_user


class ModemStockTests(TestCase):
    def setUp(self):
        cache.clear()
        self.org = make_org("MDM")
        self.owner = make_user("mdm_owner", Roles.OWNER, self.org)
        self.tech = make_user("mdm_tech", Roles.TECHNICIAN, self.org)
        self.tech2 = make_user("mdm_tech2", Roles.TECHNICIAN, self.org)
        self.c = client_for(self.owner)
        _, self.net = make_plans(self.org)
        self.cust = make_customer(self.org, self.net, mobile="9000000501", name="Asha", stb_number="")
        self.onu = StockItem.objects.create(organization=self.org, name="Syrotech ONU", category="onu",
                                            track_serials=True, sale_price=1500)
        sup = Supplier.objects.create(organization=self.org, name="Dist")
        r = self.c.post("/api/purchases", {"supplier_id": sup.id, "bill_no": "B7", "lines": [
            {"item_id": self.onu.id, "unit_price": "900", "serials": ["ONU1", "ONU2"]}]}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        self.u1 = StockUnit.objects.get(serial="ONU1")

    def move(self, user, unit, **data):
        return client_for(user).post(f"/api/stock-units/{unit.id}/move", data, format="json")

    def on_hand(self):
        return {i["name"]: i["on_hand"] for i in self.c.get("/api/stock-items").json()}["Syrotech ONU"]

    def test_full_journey_with_history_and_stock_count(self):
        self.assertEqual(self.on_hand(), "2.00")
        self.assertEqual(self.move(self.owner, self.u1, action="to_staff", staff_id=self.tech.id).status_code, 200)
        self.assertEqual(self.on_hand(), "2.00")                      # with staff = still ours, on hand
        r = self.move(self.tech, self.u1, action="issue", customer_id=self.cust.id, note="new connection")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual((r.json()["status"], r.json()["customer_name"]), ("issued", "Asha"))
        self.assertEqual(self.on_hand(), "1.00")
        self.cust.refresh_from_db()
        self.assertEqual(self.cust.stb_number, "ONU1")                # filled because it was empty

        self.cust.status = "inactive"
        self.cust.save()
        to_collect = self.c.get("/api/stock-units", {"to_collect": "1"}).json()
        rows = to_collect["results"] if isinstance(to_collect, dict) else to_collect
        self.assertEqual([u["serial"] for u in rows], ["ONU1"])

        r = self.move(self.tech, self.u1, action="take_back", condition="good")
        self.assertEqual((r.json()["status"], r.json()["held_by_name"]), ("with_staff", self.tech.name or "mdm_tech"))
        self.assertEqual(self.on_hand(), "2.00")
        self.assertEqual(self.move(self.tech, self.u1, action="back_to_stock").status_code, 200)

        kinds = [e["kind"] for e in self.c.get(f"/api/stock-units/{self.u1.id}/history").json()]
        self.assertEqual(kinds, ["back_to_stock", "taken_back", "issued", "to_staff", "purchased"])

    def test_faulty_return_leaves_stock(self):
        self.move(self.owner, self.u1, action="issue", customer_id=self.cust.id)
        r = self.move(self.owner, self.u1, action="take_back", condition="faulty")
        self.assertEqual(r.json()["status"], "faulty")
        self.assertEqual(self.on_hand(), "1.00")                      # faulty is not sellable stock
        self.assertEqual(self.move(self.owner, self.u1, action="return_supplier").json()["status"], "returned")
        self.assertEqual(self.on_hand(), "1.00")

    def test_field_staff_limits(self):
        # a technician can't take from the shelf, give away someone else's piece, or move stock around
        self.assertEqual(self.move(self.tech, self.u1, action="issue", customer_id=self.cust.id).status_code, 400)
        self.move(self.owner, self.u1, action="to_staff", staff_id=self.tech.id)
        self.assertEqual(self.move(self.tech2, self.u1, action="issue", customer_id=self.cust.id).status_code, 400)
        self.assertEqual(self.move(self.tech, self.u1, action="faulty").status_code, 403)
        self.assertEqual(self.move(self.tech, self.u1, action="to_staff", staff_id=self.tech2.id).status_code, 403)
        # status can't be changed by PATCH any more, only MAC / note (office)
        r = self.c.patch(f"/api/stock-units/{self.u1.id}", {"status": "sold", "mac": "aa-bb-cc-11-22-33"}, format="json")
        self.assertEqual((r.json()["status"], r.json()["mac"]), ("with_staff", "AA:BB:CC:11:22:33"))
        self.assertEqual(client_for(self.tech).patch(f"/api/stock-units/{self.u1.id}", {"mac": ""}, format="json")
                         .status_code, 403)

    def test_other_operator_cannot_touch(self):
        other = make_org("MDX")
        o_owner = make_user("mdx_owner", Roles.OWNER, other)
        o_cust = make_customer(other, make_plans(other)[1], mobile="9000000599", name="X")
        self.assertEqual(self.move(o_owner, self.u1, action="faulty").status_code, 404)
        r = self.move(self.owner, self.u1, action="issue", customer_id=o_cust.id)
        self.assertEqual(r.status_code, 400)


class LiveStatusTests(TestCase):
    def setUp(self):
        cache.clear()
        self.org = make_org("LIV")
        self.owner = make_user("liv_owner", Roles.OWNER, self.org)
        self.agent = make_user("liv_agent", Roles.AGENT, self.org)
        _, self.net = make_plans(self.org)
        self.ravi = make_customer(self.org, self.net, mobile="9000000601", name="Ravi", stb_number="ravi123")
        self.mala = make_customer(self.org, self.net, mobile="9000000602", name="Mala", stb_number="")
        item = StockItem.objects.create(organization=self.org, name="Router", category="router", track_serials=True)
        StockUnit.objects.create(organization=self.org, item=item, serial="RT-9", mac="AA:BB:CC:00:00:02",
                                 status="issued", customer=self.mala)
        r = client_for(self.owner).post("/api/network/connectors", {"name": "Office PC"}, format="json")
        self.assertEqual(r.status_code, 201)
        self.token = r.json()["token"]
        self.connector = NetworkConnector.objects.get()

    def report(self, devices, token=None, complete=True):
        cache.clear()   # the 30 s limit
        return APIClient().post("/api/network/report", json.dumps({"source": "mikrotik", "complete": complete,
                                                                   "devices": devices}),
                                content_type="application/json", HTTP_AUTHORIZATION=f"Connector {token or self.token}")

    def test_token_shown_once_and_only_hash_kept(self):
        self.assertTrue(self.token.startswith("lcd_"))
        self.assertNotEqual(self.connector.token_hash, self.token)
        listed = client_for(self.owner).get("/api/network/connectors").json()
        self.assertNotIn("token", listed[0])
        self.assertEqual(listed[0]["token_hint"], self.token[-4:])

    def test_bad_token_or_login_token_refused(self):
        self.assertEqual(self.report([], token="lcd_wrong").status_code, 401)
        r = APIClient().post("/api/network/report", "{}", content_type="application/json")
        self.assertEqual(r.status_code, 401)
        self.assertFalse(DeviceState.objects.exists())

    def test_report_matches_customers_and_marks_missing_offline(self):
        r = self.report([
            {"key": "ravi123", "online": True, "ip": "10.0.0.5", "uptime": 3600, "mac": "aa:bb:cc:00:00:01"},
            {"key": "mala-ppp", "online": True, "mac": "AA-BB-CC-00-00-02"},          # matched by router MAC
            {"key": "9000000601x", "online": False},                                   # not matched
        ])
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual((r.json()["devices"], r.json()["matched"], r.json()["not_matched"]), (3, 2, 1))
        d = {x.key: x for x in DeviceState.objects.all()}
        self.assertEqual((d["ravi123"].customer_id, d["ravi123"].online, d["ravi123"].mac),
                         (self.ravi.id, True, "AA:BB:CC:00:00:01"))
        self.assertEqual(d["mala-ppp"].customer_id, self.mala.id)

        r = self.report([{"key": "ravi123", "online": True}])                          # Mala missing now
        self.assertEqual(r.json()["marked_offline"], 1)
        d["mala-ppp"].refresh_from_db()
        self.assertFalse(d["mala-ppp"].online)
        self.assertIsNotNone(d["mala-ppp"].last_online_at)

        s = client_for(self.owner).get("/api/network/summary").json()
        self.assertEqual((s["online"], s["not_matched"]), (1, 1))
        self.assertTrue(s["connectors"][0]["reporting"])

    def test_link_by_hand_sticks_and_field_staff_see_one_customer(self):
        self.report([{"key": "unknown1", "online": True}])
        dev = DeviceState.objects.get()
        r = client_for(self.owner).patch(f"/api/network/devices/{dev.id}", {"customer": self.mala.id}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.report([{"key": "unknown1", "online": True}])
        dev.refresh_from_db()
        self.assertEqual((dev.customer_id, dev.linked_by_hand), (self.mala.id, True))
        agent = client_for(self.agent)
        self.assertEqual(agent.get("/api/network/devices").json()["results"], [])
        rows = agent.get("/api/network/devices", {"customer": self.mala.id}).json()["results"]
        self.assertEqual(rows[0]["key"], "unknown1")
        self.assertEqual(agent.patch(f"/api/network/devices/{dev.id}", {"customer": None}, format="json").status_code, 403)
        self.assertEqual(agent.post("/api/network/connectors", {"name": "x"}, format="json").status_code, 403)

    def test_limits(self):
        self.assertEqual(self.report([{"key": "a", "online": True}]).status_code, 200)
        again = APIClient().post("/api/network/report", json.dumps({"devices": []}), content_type="application/json",
                                 HTTP_AUTHORIZATION=f"Connector {self.token}")
        self.assertEqual(again.status_code, 429)                                       # at most every 30 s
        self.assertEqual(self.report({"not": "a list"}).status_code, 400)
        self.org.subscription_end = timezone.localdate() - timedelta(days=1)
        self.org.save()
        self.assertEqual(self.report([]).status_code, 403)                             # plan ended

    def test_deleting_connector_stops_it(self):
        client_for(self.owner).delete(f"/api/network/connectors/{self.connector.id}")
        self.assertEqual(self.report([]).status_code, 401)


class LiveStatusIsolationTests(TestCase):
    """Each operator's connector, devices and matching are its own: POPNA never sees the North India client's."""

    def setUp(self):
        cache.clear()
        self.a, self.b = make_org("ORGA"), make_org("ORGB")
        self.a_owner, self.b_owner = make_user("orga_owner", Roles.OWNER, self.a), make_user("orgb_owner", Roles.OWNER, self.b)
        # the SAME box number exists at both operators
        self.a_cust = make_customer(self.a, make_plans(self.a)[1], mobile="9000000701", name="A cust", stb_number="user1")
        self.b_cust = make_customer(self.b, make_plans(self.b)[1], mobile="9000000702", name="B cust", stb_number="user1")
        self.a_token = client_for(self.a_owner).post("/api/network/connectors", {"name": "A PC"}, format="json").json()["token"]

    def test_reports_only_touch_their_own_operator(self):
        r = APIClient().post("/api/network/report", json.dumps({"complete": True, "devices": [{"key": "user1", "online": True}]}),
                             content_type="application/json", HTTP_AUTHORIZATION=f"Connector {self.a_token}")
        self.assertEqual(r.json()["matched"], 1)
        dev = DeviceState.objects.get()
        self.assertEqual((dev.organization_id, dev.customer_id), (self.a.id, self.a_cust.id))   # never B's customer
        b = client_for(self.b_owner)
        self.assertEqual(b.get("/api/network/summary").json()["total"], 0)
        self.assertEqual(b.get("/api/network/connectors").json(), [])
        self.assertEqual(b.get("/api/network/devices").json()["results"], [])
        self.assertEqual(b.patch(f"/api/network/devices/{dev.id}", {"customer": self.b_cust.id}, format="json").status_code, 404)
        a_conn = NetworkConnector.objects.get()
        self.assertEqual(b.delete(f"/api/network/connectors/{a_conn.id}").status_code, 404)
        # A can't link its device to B's customer either
        a = client_for(self.a_owner)
        self.assertEqual(a.patch(f"/api/network/devices/{dev.id}", {"customer": self.b_cust.id}, format="json").status_code, 400)

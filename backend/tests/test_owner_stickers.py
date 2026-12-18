"""Owners / managers make and print their own QR pay stickers (billing/pay_views.py my_*, online.create_batch)."""
from django.test import TestCase
from rest_framework.exceptions import ValidationError

from billing import online
from billing.models import PaySticker
from core.models import AuditLog
from core.permissions import Roles

from .helpers import client_for, make_customer, make_org, make_plans, make_user


class OwnerStickerTests(TestCase):
    def setUp(self):
        self.org = make_org("OS1", name="Om Muruga Cable", online_pay_enabled=True)
        self.other = make_org("OS2", online_pay_enabled=True)
        cable, _ = make_plans(self.org)
        cable2, _ = make_plans(self.other)
        self.customer = make_customer(self.org, cable, mobile="9000000101", name="Ravi")
        self.other_customer = make_customer(self.other, cable2, mobile="9000000102", name="Kumar")
        self.owner = make_user("os_owner", Roles.OWNER, self.org)
        self.manager = make_user("os_manager", Roles.MANAGER, self.org)
        self.agent = make_user("os_agent", Roles.AGENT, self.org)
        self.other_owner = make_user("os2_owner", Roles.OWNER, self.other)
        self.other_agent = make_user("os2_agent", Roles.AGENT, self.other)
        self.api = client_for(self.owner)

    def make(self, count, note="", client=None):
        return (client or self.api).post("/api/my-stickers/batch", {"count": count, "note": note}, format="json")

    def test_owner_makes_stickers_that_only_their_operator_can_use(self):
        online.create_batch(5, "platform roll")                      # platform blanks take 1-5
        r = self.make(10, "Roll for Chengalpattu")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(r.json(), {"first": 6, "last": 15})
        mine = PaySticker.objects.filter(number__range=(6, 15))
        self.assertEqual(mine.filter(organization=self.org, made_by=self.owner).count(), 10)
        self.assertTrue(AuditLog.objects.filter(organization=self.org, action="stickers_made").exists())

        # Another operator's agent can't link one of them; our own agent can.
        code = mine.first().code
        with self.assertRaises(ValidationError):
            online.link_sticker(user=self.other_agent, customer=self.other_customer, code=code)
        online.link_sticker(user=self.agent, customer=self.customer, code=code)

        batches = self.api.get("/api/my-stickers/batches").json()
        self.assertEqual(batches["unused"], 9)
        self.assertEqual(len(batches["batches"]), 1)
        b = batches["batches"][0]
        self.assertEqual((b["first"], b["last"], b["count"], b["on_box"], b["made_here"], b["note"]),
                         (6, 15, 10, 1, True, "Roll for Chengalpattu"))

        # Print list: only our numbers, with who has each one.
        rows = self.api.get("/api/my-stickers?start=1&end=20").json()
        self.assertEqual(rows["operator"], "Om Muruga Cable")
        self.assertEqual([x["number"] for x in rows["results"]], list(range(6, 16)))
        self.assertEqual(rows["results"][0]["customer_name"], "Ravi")

        # The other operator sees none of them.
        other = client_for(self.other_owner).get("/api/my-stickers?start=1&end=20").json()
        self.assertEqual(other["results"], [])

    def test_platform_sticker_linked_to_us_shows_as_ours(self):
        first, _ = online.create_batch(3)
        s = PaySticker.objects.get(number=first + 1)
        online.link_sticker(user=self.agent, customer=self.customer, code=s.code)
        b = self.api.get("/api/my-stickers/batches").json()["batches"]
        self.assertEqual([(x["first"], x["made_here"], x["on_box"]) for x in b], [(first + 1, False, 1)])

    def test_limits(self):
        self.assertEqual(self.make(501).status_code, 400)
        self.assertEqual(self.make(0).status_code, 400)
        self.assertEqual(self.make(500).status_code, 201)
        self.assertEqual(self.make(500, client=client_for(self.manager)).status_code, 201)   # manager can too
        r = self.make(1)                                             # 1000 unused already
        self.assertEqual(r.status_code, 400)
        self.assertIn("1000 unused", str(r.json()))
        self.assertEqual(self.api.get("/api/my-stickers?start=1&end=501").status_code, 400)

    def test_who_can(self):
        self.assertEqual(self.make(5, client=client_for(self.agent)).status_code, 403)
        self.assertEqual(client_for(self.agent).get("/api/my-stickers/batches").status_code, 403)
        self.org.online_pay_enabled = False
        self.org.save()
        r = self.make(5)
        self.assertEqual(r.status_code, 403)
        self.assertIn("not switched on", str(r.json()))
        self.assertEqual(PaySticker.objects.count(), 0)

    def test_numbers_never_repeat_between_platform_and_operators(self):
        online.create_batch(4)
        self.make(3)
        online.create_batch(2)
        self.make(2, client=client_for(self.other_owner))
        nums = list(PaySticker.objects.order_by("number").values_list("number", flat=True))
        self.assertEqual(nums, list(range(1, 12)))

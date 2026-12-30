"""One WhatsApp language for all of an operator's customers, and WhatsApp switched on, in one action."""
from django.core.cache import cache
from django.test import TestCase

from core.models import AuditLog
from core.permissions import Roles
from customers.models import Customer
from notifications.customer_whatsapp import _language

from .helpers import client_for, make_customer, make_org, make_plans, make_user


class ApplyToAllTests(TestCase):
    def setUp(self):
        cache.clear()
        self.org, self.other = make_org("WAA"), make_org("WAB")
        cable, net = make_plans(self.org)
        self.owner = make_user("waa_owner", Roles.OWNER, self.org)
        self.agent = make_user("waa_agent", Roles.AGENT, self.org)
        self.admin = make_user("waa_admin", Roles.PLATFORM_ADMIN)
        self.c1 = make_customer(self.org, cable, mobile="9000000901", stb_number="WA1", whatsapp_language="ta")
        self.c2 = make_customer(self.org, net, mobile="9000000902", stb_number="WA2", sms_opt_in=False)
        self.theirs = make_customer(self.other, make_plans(self.other)[0], mobile="9000000903", stb_number="WA3",
                                    whatsapp_language="ta")
        self.url = f"/api/organizations/{self.org.id}/whatsapp-customers"

    def test_app_owner_sets_language_and_switches_on_for_all(self):
        info = client_for(self.admin).get(self.url).json()
        self.assertEqual((info["customers"], info["own_language"], info["opted_out"], info["on"]), (2, 1, 1, False))
        r = client_for(self.admin).post(self.url, {"language": "te", "switch_on": True, "include_opted_out": True},
                                        format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.org.refresh_from_db()
        self.assertTrue(self.org.customer_whatsapp_on())
        self.assertEqual(self.org.customer_whatsapp_language, "te")
        for c in Customer.objects.filter(organization=self.org):
            self.assertEqual(_language(c), "te")
        self.c2.refresh_from_db()
        self.assertTrue(self.c2.sms_opt_in)
        # a customer added later follows it too; another operator is untouched
        new = make_customer(self.org, self.c1.plan, mobile="9000000904", stb_number="WA4")
        self.assertEqual(_language(new), "te")
        self.theirs.refresh_from_db()
        self.assertEqual(self.theirs.whatsapp_language, "ta")
        self.assertTrue(AuditLog.objects.filter(action="whatsapp_customers_apply_all", organization=self.org).exists())

    def test_operator_needs_whatsapp_allowed_and_cannot_touch_others(self):
        c = client_for(self.owner)
        r = c.post(self.url, {"language": "te", "switch_on": True}, format="json")
        self.assertEqual(r.status_code, 400)                      # not allowed by the app owner yet
        self.assertEqual(c.post(self.url, {"language": "te"}, format="json").status_code, 200)   # language only: fine
        self.org.whatsapp_customers_enabled = True
        self.org.save()
        r = c.post(self.url, {"language": "hi", "switch_on": True, "include_opted_out": False}, format="json")
        self.assertEqual(r.status_code, 200)
        self.c2.refresh_from_db()
        self.assertFalse(self.c2.sms_opt_in)                      # opted-out customers left alone unless asked
        self.assertEqual(c.post(f"/api/organizations/{self.other.id}/whatsapp-customers", {"language": "te"},
                                format="json").status_code, 404)
        self.assertEqual(client_for(self.agent).post(self.url, {"language": "te"}, format="json").status_code, 403)
        self.assertEqual(c.post(self.url, {"language": "xx"}, format="json").status_code, 400)

    def test_customer_own_choice_after_apply_wins(self):
        client_for(self.admin).post(self.url, {"language": "te", "switch_on": True}, format="json")
        Customer.objects.filter(pk=self.c1.pk).update(whatsapp_language="en")
        self.c1.refresh_from_db()
        self.assertEqual(_language(self.c1), "en")

"""'View as operator': app owner gets a 30-minute read-only look; owner's password and sessions untouched."""
from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken

from core.models import AuditLog
from core.permissions import Roles

from .helpers import client_for, make_customer, make_org, make_plans, make_user


def bearer(token):
    c = APIClient()
    c.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    return c


class SupportViewTests(TestCase):
    def setUp(self):
        cache.clear()
        self.org, self.other = make_org("SUPA"), make_org("SUPB")
        self.owner = make_user("sup_owner", Roles.OWNER, self.org)
        self.owner.set_password("Owner-pass-123")
        self.owner.save()
        make_user("sup_other_owner", Roles.OWNER, self.other)
        make_customer(self.org, make_plans(self.org)[1], mobile="9000000801", name="Mine")
        make_customer(self.other, make_plans(self.other)[1], mobile="9000000802", name="Theirs")
        self.admin = make_user("sup_admin", Roles.PLATFORM_ADMIN)
        self.owner_refresh = APIClient().post("/api/auth/login", {"username": "sup_owner", "password": "Owner-pass-123"},
                                              format="json").json()["refresh"]

    def _open(self):
        r = client_for(self.admin).post(f"/api/organizations/{self.org.id}/support-view")
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def test_read_only_view_of_that_operator_only(self):
        data = self._open()
        self.assertEqual((data["username"], data["minutes"]), ("sup_owner", 30))
        self.assertNotIn("refresh", data)
        c = bearer(data["access"])
        me = c.get("/api/auth/me").json()
        self.assertEqual(me["username"], "sup_owner")
        self.assertEqual(me["support_view"]["by"], self.admin.display_name)
        body = c.get("/api/customers").json()
        names = [x["name"] for x in (body["results"] if isinstance(body, dict) else body)]
        self.assertEqual(names, ["Mine"])                      # never another operator's data
        # every change is refused, whatever the endpoint
        for method, url in [("post", "/api/customers"), ("patch", "/api/auth/me"), ("post", "/api/auth/logout"),
                            ("delete", "/api/customers/1"), ("put", "/api/organizations/me")]:
            r = getattr(c, method)(url, {}, format="json")
            self.assertEqual(r.status_code, 403, (method, url))
            self.assertEqual(r.json()["code"], "support_read_only")

    def test_owner_password_and_sessions_untouched(self):
        hashed = self.owner.password
        self._open()
        self.owner.refresh_from_db()
        self.assertEqual(self.owner.password, hashed)
        self.assertFalse(BlacklistedToken.objects.exists())
        self.assertEqual(APIClient().post("/api/auth/refresh", {"refresh": self.owner_refresh}, format="json").status_code, 200)

    def test_visit_listed_for_owner_and_only_app_owner_can_open(self):
        self._open()
        visits = client_for(self.owner).get("/api/account/support-visits").json()
        self.assertEqual(len(visits), 1)
        self.assertEqual(visits[0]["by"], self.admin.display_name)
        self.assertEqual(AuditLog.objects.get(action="support_view").organization_id, self.org.id)
        self.assertEqual(client_for(make_user("sup_other_owner2", Roles.OWNER, self.other))
                         .get("/api/account/support-visits").json(), [])
        # an operator can't open another operator (or itself) this way
        self.assertEqual(client_for(self.owner).post(f"/api/organizations/{self.org.id}/support-view").status_code, 403)

    def test_stops_when_app_owner_is_switched_off(self):
        c = bearer(self._open()["access"])
        self.admin.is_active = False
        self.admin.save()
        self.assertEqual(c.get("/api/auth/me").status_code, 401)

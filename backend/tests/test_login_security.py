"""Login attack tests: password guessing (one IP, many IPs, behind Cloudflare), user enumeration, stolen or
old tokens, forged tokens, switched-off logins, server admin accounts, and the real-IP logic."""
import base64
import json
from datetime import timedelta

from django.core.cache import cache
from django.test import RequestFactory, TestCase, override_settings
from rest_framework.test import APIClient

from core.clientip import real_client_ip
from core.permissions import Roles

from .helpers import client_for, make_org, make_user

PW = "Str0ng-Pass!9"
CF_EDGE = "162.158.1.1"  # a Cloudflare address


def login(username, password, **headers):
    return APIClient().post("/api/auth/login", {"username": username, "password": password}, format="json", **headers)


class RealClientIpTests(TestCase):
    def ip(self, **meta):
        return real_client_ip({"REMOTE_ADDR": "172.18.0.5", **meta})  # Caddy on the Docker network

    def test_cloudflare_visitor_ip_used_only_when_hop_is_cloudflare(self):
        self.assertEqual(self.ip(HTTP_X_FORWARDED_FOR=CF_EDGE, HTTP_CF_CONNECTING_IP="49.36.1.2"), "49.36.1.2")
        # not via Cloudflare: a faked CF-Connecting-IP is ignored
        self.assertEqual(self.ip(HTTP_X_FORWARDED_FOR="49.36.9.9", HTTP_CF_CONNECTING_IP="1.2.3.4"), "49.36.9.9")
        # only the LAST X-Forwarded-For entry (added by Caddy) counts; earlier ones can be faked
        self.assertEqual(self.ip(HTTP_X_FORWARDED_FOR="8.8.8.8, 49.36.9.9"), "49.36.9.9")
        # junk headers: fall back to the connecting address
        self.assertEqual(self.ip(HTTP_X_FORWARDED_FOR="not-an-ip", HTTP_CF_CONNECTING_IP="x"), "172.18.0.5")
        # a public address connecting directly cannot use X-Forwarded-For at all
        self.assertEqual(real_client_ip({"REMOTE_ADDR": "49.36.7.7", "HTTP_X_FORWARDED_FOR": "1.1.1.1"}), "49.36.7.7")
        self.assertEqual(self.ip(HTTP_X_FORWARDED_FOR="2606:4700::1", HTTP_CF_CONNECTING_IP="2401:4900::5"), "2401:4900::5")


@override_settings(LOGIN_FAIL_LIMIT=5, LOGIN_LOCK_MINUTES=15)
class LoginGuessingTests(TestCase):
    def setUp(self):
        cache.clear()
        self.org = make_org("LS1")
        self.owner = make_user("ls_owner", Roles.OWNER, org=self.org)
        self.owner.set_password(PW)
        self.owner.save()
        self.other = make_user("ls_other", Roles.MANAGER, org=self.org)
        self.other.set_password(PW)
        self.other.save()

    def test_unknown_user_and_wrong_password_look_the_same(self):
        a, b = login("no_such_user", "x"), login("ls_owner", "wrong")
        self.assertEqual((a.status_code, b.status_code), (401, 401))
        self.assertEqual(a.json(), b.json())

    def test_switched_off_login_looks_like_wrong_password(self):
        self.owner.is_active = False
        self.owner.save()
        r = login("ls_owner", PW)
        self.assertEqual(r.status_code, 401)
        self.assertEqual(r.json(), login("no_such_user", "x").json())

    def test_one_login_locked_after_wrong_passwords_from_many_ips(self):
        for i in range(5):  # each from a different visitor IP behind Cloudflare
            r = login("ls_owner", "wrong", HTTP_X_FORWARDED_FOR=CF_EDGE, HTTP_CF_CONNECTING_IP=f"49.36.0.{i}")
            self.assertEqual(r.status_code, 401)
        r = login("ls_owner", PW, HTTP_X_FORWARDED_FOR=CF_EDGE, HTTP_CF_CONNECTING_IP="49.36.0.99")
        self.assertEqual(r.status_code, 429)  # even the right password, while locked
        self.assertEqual(r.json()["code"], "login_locked")
        self.assertEqual(login("LS_OWNER ", PW).status_code, 429)  # case / spaces do not dodge the lock
        self.assertEqual(login("ls_other", PW).status_code, 200)  # other logins unaffected

    def test_right_password_resets_the_count(self):
        for _ in range(4):
            login("ls_owner", "wrong")
        self.assertEqual(login("ls_owner", PW).status_code, 200)
        for _ in range(4):
            self.assertEqual(login("ls_owner", "wrong").status_code, 401)
        self.assertEqual(login("ls_owner", PW).status_code, 200)

    def test_server_admin_cannot_use_the_app(self):
        admin = make_user("ls_root", Roles.PLATFORM_ADMIN, is_superuser=True, is_staff=True)
        admin.set_password(PW)
        admin.save()
        r = login("ls_root", PW)
        self.assertEqual(r.status_code, 401)
        self.assertNotIn("access", r.json())


class TokenTests(TestCase):
    def setUp(self):
        cache.clear()
        self.org = make_org("LS2")
        self.owner = make_user("tk_owner", Roles.OWNER, org=self.org)
        self.owner.set_password(PW)
        self.owner.save()
        self.tokens = login("tk_owner", PW).json()

    def api(self, access):
        c = APIClient()
        c.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")
        return c.get("/api/auth/me")

    def refresh(self, token):
        return APIClient().post("/api/auth/refresh", {"refresh": token}, format="json")

    def test_refresh_rotates_and_old_refresh_dies(self):
        r = self.refresh(self.tokens["refresh"])
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.refresh(self.tokens["refresh"]).status_code, 401)  # re-use refused

    def test_logout_kills_refresh(self):
        c = APIClient()
        c.credentials(HTTP_AUTHORIZATION=f"Bearer {self.tokens['access']}")
        self.assertEqual(c.post("/api/auth/logout", {"refresh": self.tokens["refresh"]}, format="json").status_code, 204)
        self.assertEqual(self.refresh(self.tokens["refresh"]).status_code, 401)

    def test_switched_off_user_loses_access_at_once(self):
        self.assertEqual(self.api(self.tokens["access"]).status_code, 200)
        self.owner.is_active = False
        self.owner.save()
        self.assertEqual(self.api(self.tokens["access"]).status_code, 401)
        self.assertEqual(self.refresh(self.tokens["refresh"]).status_code, 401)

    def test_password_change_by_platform_ends_old_sessions(self):
        platform = make_user("tk_platform", Roles.PLATFORM_ADMIN)
        r = client_for(platform).patch(f"/api/users/{self.owner.id}", {"password": "An0ther-Pass!7"}, format="json")
        self.assertIn(r.status_code, (200, 202), r.content)
        self.assertEqual(self.refresh(self.tokens["refresh"]).status_code, 401)

    def test_forged_tokens_refused(self):
        head, body, sig = self.tokens["access"].split(".")
        pad = lambda s: s + "=" * (-len(s) % 4)  # noqa: E731
        claims = json.loads(base64.urlsafe_b64decode(pad(body)))
        enc = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).decode().rstrip("=")  # noqa: E731
        other = make_user("tk_victim", Roles.OWNER, org=make_org("LS3"))
        # 1. change the user id, keep the old signature
        self.assertEqual(self.api(f"{head}.{enc({**claims, 'user_id': str(other.id)})}.{sig}").status_code, 401)
        # 2. "alg: none"
        none = enc({"alg": "none", "typ": "JWT"})
        self.assertEqual(self.api(f"{none}.{enc({**claims, 'user_id': str(other.id)})}.").status_code, 401)
        # 3. refresh token used as an access token
        self.assertEqual(self.api(self.tokens["refresh"]).status_code, 401)
        # 4. garbage
        self.assertEqual(self.api("abc.def.ghi").status_code, 401)

    def test_customer_token_never_works_for_staff(self):
        from rest_framework_simplejwt.tokens import AccessToken
        t = AccessToken()
        t["scope"] = "customer"
        t["customer_id"] = 1
        t["user_id"] = str(self.owner.id)  # even with a staff user id inside
        self.assertEqual(self.api(str(t)).status_code, 401)

    def test_expired_access_refused(self):
        from rest_framework_simplejwt.tokens import AccessToken
        t = AccessToken.for_user(self.owner)
        t.set_exp(lifetime=-timedelta(minutes=1))
        self.assertEqual(self.api(str(t)).status_code, 401)

"""App health: the app reports its own slow / failed calls. Anyone may report (throttled); only the platform
admin reads; who reported comes from a signed token only; no personal data is kept."""
from datetime import timedelta

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from core.models import ClientIssue
from core.permissions import Roles
from portal.auth import issue_tokens as tokens_for_customer

from .helpers import client_for, make_customer, make_org, make_plans, make_user


def issue(**kw):
    base = {"kind": "failed", "at": timezone.now().isoformat(), "method": "get", "path": "/api/contacts",
            "page": "/admin/collect", "status": None, "error": "timeout of 30000ms exceeded", "ms": 30012,
            "net": "4g", "rtt": 350, "down": 1.45, "online": True, "bg": False, "v": "1.0.0+abc"}
    base.update(kw)
    return base


class ClientIssueTests(TestCase):
    def setUp(self):
        cache.clear()
        self.org = make_org("CI1")
        self.cable, _ = make_plans(self.org)
        self.agent = make_user("ci_agent", Roles.AGENT, self.org)
        self.owner = make_user("ci_owner", Roles.OWNER, self.org)
        self.admin = make_user("ci_padmin", Roles.PLATFORM_ADMIN)

    def post(self, issues, token=None, ua="Mozilla/5.0 (Linux; Android 14)"):
        c = APIClient(HTTP_USER_AGENT=ua)
        if token:
            c.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
        return c.post("/api/client-issues", {"issues": issues}, format="json")

    def test_logged_in_report_is_tied_to_the_verified_user_and_cleaned(self):
        tok = str(AccessToken.for_user(self.agent))
        r = self.post([issue(path="https://api.lcodesk.in/api/contacts/123?q=Ravi%20Kumar&mobile=98400",
                             page="/admin/customers/45?tab=bills", method="get;drop", error="x\n" * 200,
                             organization=999, role="owner")], token=tok)
        self.assertEqual(r.status_code, 201, r.content)
        i = ClientIssue.objects.get()
        self.assertEqual((i.organization_id, i.user_id, i.role), (self.org.id, self.agent.id, "agent"))
        self.assertEqual((i.path, i.page, i.method), ("/contacts/:id", "/admin/customers/:id", ""))  # junk method dropped
        self.assertNotIn("Ravi", i.path + i.page)
        self.assertLessEqual(len(i.error), 120)
        self.assertEqual((i.network, i.device, i.duration_ms), ("4g", "android", 30012))

    def test_expired_login_still_counts_but_a_forged_one_does_not(self):
        tok = AccessToken.for_user(self.agent)
        tok.set_exp(lifetime=-timedelta(hours=2))
        self.post([issue()], token=str(tok))
        self.assertEqual(ClientIssue.objects.get().user_id, self.agent.id)
        ClientIssue.objects.all().delete()
        forged = str(tok)[:-4] + "AAAA"
        self.post([issue()], token=forged)
        self.post([issue()], token="not-a-token")
        self.assertEqual(list(ClientIssue.objects.values_list("user_id", "organization_id", "role")), [(None, None, "")] * 2)

    def test_customer_login_and_logged_out_reports(self):
        cust = make_customer(self.org, self.cable)
        ctok = tokens_for_customer(cust)["access"]
        self.post([issue(page="/customer/dashboard")], token=ctok)
        self.post([issue(page="/login", path="/api/auth/login")])
        rows = list(ClientIssue.objects.order_by("id").values_list("organization_id", "role"))
        self.assertEqual(rows, [(self.org.id, "customer"), (None, "")])

    def test_bad_input_is_skipped_and_capped(self):
        r = self.post([issue(kind="hack"), issue(ms=-5), "junk", issue(net="satellite", at="1999-01-01T00:00:00Z")]
                      + [issue()] * 60)
        self.assertEqual(r.status_code, 201)
        self.assertEqual(r.json()["saved"], 47)  # first 50 looked at: 3 bad, 47 good; 10 over the cap
        self.assertEqual(r.json()["skipped"], 17)  # 3 bad + 14 over the cap
        odd = ClientIssue.objects.order_by("id").first()
        self.assertEqual(odd.network, "unknown")
        self.assertGreater(odd.occurred_at, timezone.now() - timedelta(minutes=5))  # wrong phone clock -> server time
        for body in ({}, {"issues": []}, {"issues": "x"}):
            self.assertEqual(APIClient().post("/api/client-issues", body, format="json").status_code, 400)

    def test_reports_are_rate_limited_per_ip(self):
        from core.client_issues import _ReportThrottle
        saved = _ReportThrottle.THROTTLE_RATES
        _ReportThrottle.THROTTLE_RATES = {**saved, "client_issues": "3/min"}
        try:
            codes = [self.post([issue()]).status_code for _ in range(5)]
        finally:
            _ReportThrottle.THROTTLE_RATES = saved
        self.assertEqual(codes, [201, 201, 201, 429, 429])
        self.assertEqual(ClientIssue.objects.count(), 3)

    def test_only_platform_admin_reads_the_summary(self):
        self.post([issue()], token=str(AccessToken.for_user(self.agent)))
        self.post([issue(kind="slow", ms=7000, error="", net="wifi", page="/admin/dashboard", path="/api/dashboard/stats")],
                  token=str(AccessToken.for_user(self.owner)), ua="Mozilla/5.0 (iPhone; CPU iPhone OS 17_6)")
        self.assertEqual(APIClient().get("/api/client-issues").status_code, 401)
        def bearer(u):
            c = APIClient(); c.credentials(HTTP_AUTHORIZATION=f"Bearer {AccessToken.for_user(u)}"); return c
        for u in (self.owner, self.agent):
            self.assertEqual(bearer(u).get("/api/client-issues").status_code, 403)
        r = bearer(self.admin).get("/api/client-issues", {"days": 7})
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertEqual((d["total"], d["failed"], d["slow"], d["slow_median_ms"]), (2, 1, 1, 7000))
        self.assertEqual({x["network"] for x in d["by_network"]}, {"4g", "wifi"})
        self.assertEqual({x["device"] for x in d["by_device"]}, {"android", "iphone"})
        self.assertEqual(d["by_operator"][0]["organization__name"], self.org.name)
        self.assertEqual(sum(d["by_hour"]), 2)
        self.assertEqual(bearer(self.admin).get("/api/client-issues", {"kind": "slow"}).json()["total"], 1)
        self.assertEqual(bearer(self.admin).get("/api/client-issues", {"organization": 999999}).json()["total"], 0)

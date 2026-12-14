# Monitoring: get an email before an operator calls you

| What breaks | Who notices | Email within |
|---|---|---|
| Server error (HTTP 500) or a failed scheduler job | **Sentry** | ~1 minute |
| API or database not answering | **UptimeRobot** → `https://api.lcodesk.in/api/health` | 5–10 minutes |
| Website not loading | **UptimeRobot** → `https://lcodesk.in` | 5–10 minutes |
| Scheduler stopped (no SMS, no bills) | **healthchecks.io** check `lcodesk-scheduler` | 15 minutes |
| Nightly backup failed or missed | **healthchecks.io** check `lcodesk-db-backup` | next morning |
| Slow / failed calls on operators' phones | **App health** screen (platform admin) | look weekly |

All free plans. No new server, nothing new on AWS.
Every URL / key below goes only in `backend/.env` on the server (typed in nano): never in git or chat.

---

## 1. Sentry (server errors)

What it sends: the error, file and line, the URL path. **Never** request bodies, query strings, tokens,
cookies, IPs, the logged-in user or code variables (they can hold customer names and mobile numbers).
The same error is sent at most once per 10 minutes, so a repeating failure can't use up the free quota.
Code: `backend/core/sentry.py`. Tests: `backend/tests/test_monitoring.py`.

**Console**
1. sentry.io → **Sign up** (free Developer plan). Data storage region: either is fine.
2. **Create project** → platform **Django** → alert: **Alert me on every new issue** → name `lcodesk-api`.
3. Copy the **DSN** (`https://...@o....ingest.sentry.io/...`). Later: Settings → Projects → lcodesk-api → Client Keys (DSN).

**Server**
```bash
cd ~/lco-desk/backend
nano .env
#   SENTRY_DSN=https://...                 (the DSN from step 3)
docker compose -f docker-compose.aws.yml up -d --build web scheduler
docker compose -f docker-compose.aws.yml exec web python manage.py sentry_test
```
`Sent.` → within a minute an email "RuntimeError: LCO Desk Sentry test" and the issue in Sentry → Issues.
Open it, check there is no customer data, then **Resolve** it.

---

## 2. UptimeRobot (API + website up?)

uptimerobot.com → **Sign up** (free) → **New monitor**, twice:

| Field | API | Website |
|---|---|---|
| Monitor type | HTTP(s) | HTTP(s) |
| Friendly name | `LCO Desk API` | `LCO Desk website` |
| URL | `https://api.lcodesk.in/api/health` | `https://lcodesk.in` |
| Interval | 5 minutes | 5 minutes |
| Alert contact | your email (also the mobile app, if you install it) | same |

`/api/health` answers `{"status":"ok"}` only when the API **and** the database work; otherwise 503.
If a monitor shows **403** while the site works in your browser, Cloudflare is blocking the checker:
Cloudflare → Security → WAF → custom rule "Skip" for `http.user_agent contains "UptimeRobot"`.

---

## 3. healthchecks.io: scheduler alive?

The scheduler sends SMS every 30 s and makes bills and reminders daily. If its container stops, nothing
errors: things just stop happening. With this, it pings every 5 minutes; a missed ping = email.

healthchecks.io → **Add Check**
- Name `lcodesk-scheduler`, **Period 5 minutes**, **Grace 10 minutes**
- Copy its ping URL

```bash
cd ~/lco-desk/backend
nano .env
#   SCHEDULER_HEALTHCHECK_URL=https://hc-ping.com/...      (the NEW check's URL, not the backup one)
docker compose -f docker-compose.aws.yml up -d scheduler
```
Within 5 minutes the check turns green. A cycle that fails pings `/fail` (red) and the error goes to Sentry.

---

## Test the alerts once (5 minutes)
```bash
cd ~/lco-desk/backend
docker compose -f docker-compose.aws.yml stop scheduler    # healthchecks email within ~15 min
docker compose -f docker-compose.aws.yml start scheduler   # turns green again
```
UptimeRobot: pause/resume the monitor to see its emails; don't stop the API for a test.

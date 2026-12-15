# Owner's 9 PM summary and phone notifications

Every night at 9 PM (`SCHEDULE_OWNER_SUMMARY_AT`) LCO Desk saves each operator's day:
collected (cash / UPI / online), by staff, cancelled receipts, cash still with staff, still to pay this month,
open complaints. Owners and managers see it on the Dashboard (**Day summary**, today live + the last 7 days),
and get it as a phone notification if they switched that on. Code: `core/daily_summary.py`, `core/push.py`.

The notification says only totals ("Today: ₹12,340 collected (54) · Cash with staff ₹4,200 · 132 still to pay"),
never a customer's name or number.

## One-time setup (server)
```bash
cd ~/lco-desk/backend
docker compose -f docker-compose.aws.yml exec web python manage.py vapid_keys
nano .env      # paste the two lines it printed: VAPID_PUBLIC_KEY=... and VAPID_PRIVATE_KEY=...
docker compose -f docker-compose.aws.yml up -d web scheduler
```
Keep the keys: changing them later means every owner has to switch notifications on again.
Without the keys the Day summary still works; only the phone notification is off (the switch is hidden).

## Owner (each phone)
Dashboard → **Day summary** → **Turn on** → Allow. A test notification arrives straight away.
- Android: Chrome or the installed app. Works with the app closed.
- iPhone (iOS 16.4+): only after Share → **Add to Home Screen**, opening LCO Desk from that icon.
- Logging out stops notifications on that phone.

## Later: SMS
When the new DLT template is approved, the same numbers can go by SMS too (`notification_text()` is the text).

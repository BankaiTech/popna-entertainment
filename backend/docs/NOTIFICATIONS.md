# Owner's 8 PM summary and phone notifications

Every night at 8 PM (`SCHEDULE_OWNER_SUMMARY_AT`) LCO Desk saves each operator's day:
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

## WhatsApp to the owner (Meta Cloud API)

At 8 PM the owner also gets the day summary on WhatsApp, if the superadmin ticked
**WhatsApp day summary to the owner at 8 PM** for that operator. It goes to the operator's **owner mobile**.

- Meta charges per delivered message: utility template, about ₹0.115 + 18% GST (≈ ₹4 per operator per month).
- Sent once per day. A scheduler restart doesn't send it again (`DailySummary.whatsapp_sent_at`).
- A failure (expired token, template paused) goes to Sentry the same night and is saved in `DailySummary.whatsapp_error`.
- Ask each owner before switching it on (WhatsApp requires opt-in), and check their number is on WhatsApp.

### One-time Meta setup

1. **Business portfolio:** business.facebook.com → create one (business name as on GST/PAN).
2. **App:** developers.facebook.com → My Apps → Create app → use case *Connect with customers through
   WhatsApp* → pick that business portfolio.
3. **Phone number:** app → WhatsApp → API Setup → *Add phone number*.
   - Use the spare number. It must not be on WhatsApp (delete WhatsApp from it first if it is).
   - Display name `LCO Desk`. Verify by SMS / call code.
   - Wait until the display name shows **Approved**.
4. **Billing:** WhatsApp Manager → Billing → add a payment method. Choose **INR** when asked (it can't be changed later).
5. **Template:** WhatsApp Manager → Message templates → Create.
   - Category **Utility**, name `lco_day_summary`.
   - Add language **Tamil** and **English** with the texts below. Give sample values when asked.
   - If Meta re-categorises it as Marketing (≈ ₹0.86/message), edit the wording and resubmit as Utility.
6. **Permanent token:** business.facebook.com → Settings → Users → **System users** → Add (Admin).
   - Assign assets: the app (Full control) and the WhatsApp account (Full control).
   - *Generate token*: choose the app, expiry **Never**, permissions `whatsapp_business_messaging` and
     `whatsapp_business_management`.
   - Copy the token straight into the server `.env` (next step). Never into git, chat or screenshots.
7. **Phone number ID:** app → WhatsApp → API Setup, under the number (a long number, not the mobile itself).

### Server

```bash
cd ~/lco-desk/backend && nano .env
#   WHATSAPP_BACKEND=meta
#   WHATSAPP_ACCESS_TOKEN=<system user token>
#   WHATSAPP_PHONE_NUMBER_ID=<phone number id>
docker compose -f docker-compose.aws.yml up -d --force-recreate web scheduler
docker compose -f docker-compose.aws.yml exec web python manage.py whatsapp_test <OPERATOR_CODE>
```

`whatsapp_test` sends today's numbers to that operator's owner now, even with the switch off. Then tick the
switch in Superadmin → Organizations.

Optional `.env`: `WHATSAPP_SUMMARY_LANGUAGES=ta,en` (languages approved for the template; the first is the
fallback), `WHATSAPP_SUMMARY_TEMPLATE`, `WHATSAPP_API_VERSION` (default v26.0).
Language used: the owner's app language, else the operator's, else Tamil.

### Template text (`lco_day_summary`, Utility)

The 11 values are filled by `core/daily_summary.py: whatsapp_params()` in this order.

English (`en`):

```
Day summary for {{1}}, {{2}}

Collected today: ₹{{3}} ({{4}} receipts)
Cash: ₹{{5}}
UPI: ₹{{6}}
Online / other: ₹{{7}}

Cash still with staff: ₹{{8}}
Still to pay this month: {{9}} bills, ₹{{10}}
Open complaints: {{11}}

Open the LCO Desk app for full details.
```

Tamil (`ta`):

```
நாள் கணக்கு சுருக்கம்: {{1}}, {{2}}

இன்றைய வசூல்: ₹{{3}} ({{4}} ரசீதுகள்)
ரொக்கம்: ₹{{5}}
UPI: ₹{{6}}
ஆன்லைன் / பிற: ₹{{7}}

ஊழியர்களிடம் உள்ள ரொக்கம்: ₹{{8}}
இந்த மாதம் செலுத்த வேண்டியவை: {{9}} பில்கள், ₹{{10}}
நிலுவையில் உள்ள புகார்கள்: {{11}}

முழு விவரங்களுக்கு LCO Desk செயலியைத் திறக்கவும்.
```

Sample values for Meta's review: `Om Muruga Cable Network`, `16 Dec 2026`, `12,450`, `48`, `8,200`, `3,250`,
`1,000`, `2,300`, `65`, `15,600`, `3`.

## Later: SMS
When the new DLT template is approved, the same numbers can go by SMS too (`notification_text()` is the text).

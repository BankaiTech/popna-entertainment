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

### Delivery webhook (was it delivered, or why not)

Meta's "OK" when we send only means *queued*. A message can still fail later (no payment method on the
WhatsApp account, test number, number not on WhatsApp, paused template). Meta reports that on a webhook:
`core/whatsapp_webhook.py` saves it, and it shows in **Superadmin → App health → WhatsApp messages** and in each
operator's **SMS log** (Delivered / Read / Failed with the reason). A customer receipt that fails gets its SMS
credit back and the SMS receipt is sent instead.

1. **App secret:** developers.facebook.com → your app → App settings → Basic → App secret → Show.
2. **Verify token:** any long random text you make up, e.g. on the server: `openssl rand -hex 24`.
3. Server `.env` (nano, never git):
   ```
   WHATSAPP_APP_SECRET=<app secret>
   WHATSAPP_WEBHOOK_VERIFY_TOKEN=<the random text>
   ```
   then `docker compose -f docker-compose.aws.yml up -d --force-recreate web scheduler`.
4. Meta app → WhatsApp → **Configuration** → Webhook → Edit:
   Callback URL `https://api.lcodesk.in/api/whatsapp/webhook`, Verify token = the same random text →
   **Verify and save**. Then under Webhook fields → **messages** → Subscribe
   (optional: **message_template_status_update**, so a paused / rejected template reaches Sentry).
5. Test: `docker compose -f docker-compose.aws.yml exec web python manage.py whatsapp_test POPNA`
   — it waits up to 60 s and prints *Delivered* or *Not delivered: <reason>*.

Every POST must be signed by Meta with the app secret; anything else gets 403. Only the last 4 digits of the
number are kept, and rows are deleted after 90 days.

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

## WhatsApp to customers

Register these templates in Meta before switching any operator on (`lco_cable_due` only matters for operators whose SMS you switch off). Both go in WhatsApp Manager → Message templates → Create template.

### Settings for both templates

- **Category:** Utility (not Marketing). If Meta changes it to Marketing, edit the wording slightly and submit again.
- **Type:** Default. `lco_renew_reminder` and `lco_cable_due`: no header. `lco_payment_receipt`: **Header = Document** (the PDF receipt). No footer, no buttons.
- **Names (exactly, lowercase):** `lco_renew_reminder`, `lco_payment_receipt` and `lco_cable_due`.
- **Languages:** add all 6, each as the same template name with a different language: Tamil, English, Hindi, Telugu, Kannada, Malayalam. For English choose **English** (code `en`), not English (US) or English (UK).
- **Variable type:** Number ({{1}}, {{2}} ...). Copy the body exactly, including the ₹ sign before {{3}} and {{2}}.
- Wait until every language shows **Active** before switching an operator on.

### Template 1: `lco_renew_reminder` (renewal reminder)

Sent at 10 AM, 1 to 4 days before a plan or OTT / IPTV pack ends (the operator picks the day).

| Variable | Filled with | Sample value |
|---|---|---|
| {{1}} | Customer name | Kavitha |
| {{2}} | Packs ending, with end dates | see each language |
| {{3}} | Amount (without ₹) | 799 |
| {{4}} | Operator name | Om Muruga Cable Network |
| {{5}} | Customer's pay link | https://lcodesk.in/p/abcd1234ef |

#### Tamil (`ta`)

```
வணக்கம் {{1}}, நாங்கள் {{4}}.

உங்கள் திட்டம் விரைவில் முடிகிறது: {{2}}

ரீசார்ஜ் தொகை: ₹{{3}}
ஆன்லைனில் செலுத்த: {{5}}

சேவை தடையின்றி தொடர, நேரத்தில் ரீசார்ஜ் செய்யுங்கள். நன்றி!
```

Sample for {{2}}: `Sun NXT (24 Dec 2026 அன்று முடிகிறது)`

#### English (`en`)

```
Hello {{1}}, this is {{4}}.

Your plan is ending soon: {{2}}

Renewal amount: ₹{{3}}
Pay online here: {{5}}

Please renew on time so your service continues without a break. Thank you!
```

Sample for {{2}}: `Sun NXT (ends 24 Dec 2026)`

#### Hindi (`hi`)

```
नमस्ते {{1}}, हम {{4}} से बोल रहे हैं।

आपका प्लान जल्द खत्म हो रहा है: {{2}}

रिन्यू राशि: ₹{{3}}
ऑनलाइन भुगतान करें: {{5}}

सेवा बिना रुकावट चलती रहे, इसके लिए समय पर रिन्यू करें। धन्यवाद!
```

Sample for {{2}}: `Sun NXT (24 Dec 2026 को खत्म)`

#### Telugu (`te`)

```
నమస్కారం {{1}}, మేము {{4}} నుండి.

మీ ప్లాన్ త్వరలో ముగుస్తోంది: {{2}}

రిన్యూ మొత్తం: ₹{{3}}
ఆన్‌లైన్‌లో చెల్లించండి: {{5}}

సేవ అంతరాయం లేకుండా కొనసాగడానికి సమయానికి రిన్యూ చేయండి. ధన్యవాదాలు!
```

Sample for {{2}}: `Sun NXT (24 Dec 2026న ముగుస్తుంది)`

#### Kannada (`kn`)

```
ನಮಸ್ಕಾರ {{1}}, ನಾವು {{4}} ಇಂದ.

ನಿಮ್ಮ ಪ್ಲಾನ್ ಶೀಘ್ರದಲ್ಲೇ ಮುಗಿಯುತ್ತಿದೆ: {{2}}

ನವೀಕರಣ ಮೊತ್ತ: ₹{{3}}
ಆನ್‌ಲೈನ್‌ನಲ್ಲಿ ಪಾವತಿಸಿ: {{5}}

ಸೇವೆ ನಿರಂತರವಾಗಿ ಮುಂದುವರಿಯಲು ಸಮಯಕ್ಕೆ ಸರಿಯಾಗಿ ನವೀಕರಿಸಿ. ಧನ್ಯವಾದಗಳು!
```

Sample for {{2}}: `Sun NXT (24 Dec 2026 ರಂದು ಮುಗಿಯುತ್ತದೆ)`

#### Malayalam (`ml`)

```
നമസ്കാരം {{1}}, ഞങ്ങൾ {{4}} ആണ്.

നിങ്ങളുടെ പ്ലാൻ ഉടൻ അവസാനിക്കുന്നു: {{2}}

പുതുക്കൽ തുക: ₹{{3}}
ഓൺലൈനായി അടയ്ക്കാൻ: {{5}}

സേവനം തടസ്സമില്ലാതെ തുടരാൻ സമയത്ത് പുതുക്കുക. നന്ദി!
```

Sample for {{2}}: `Sun NXT (24 Dec 2026-ന് അവസാനിക്കും)`

### Template 2: `lco_payment_receipt` (payment receipt, PDF attached)

Sent when any customer pays (cable or broadband; online, or cash / UPI to an agent), instead of the SMS receipt. Several packs paid together = one message with one PDF.

**This template has a header:** in Meta choose **Header → Document** (not Text, not Image). Meta asks for a sample document: upload the file **sample-receipt.pdf** I sent you. Every real message attaches that customer's own PDF receipt there.

| Variable | Filled with | Sample value |
|---|---|---|
| {{1}} | Customer name | Kavitha |
| {{2}} | Amount paid (without ₹) | 799 |
| {{3}} | What was paid for (cable: month; broadband: packs with new end dates) | see each language |
| {{4}} | Operator name | Om Muruga Cable Network |

#### Tamil (`ta`)

```
வணக்கம் {{1}}, நாங்கள் {{4}}.

{{3}} க்கான ₹{{2}} பெற்றுக்கொண்டோம்.

உங்கள் ரசீது PDF ஆக இணைக்கப்பட்டுள்ளது. பணம் செலுத்தியதற்கு நன்றி!
```

Sample for {{3}}: `RailWire 40 Mbps (25 Jan 2027 வரை), Sun NXT (24 Mar 2027 வரை)`

#### English (`en`)

```
Hello {{1}}, this is {{4}}.

We have received ₹{{2}} for {{3}}.

Your receipt is attached as a PDF. Thank you for your payment!
```

Sample for {{3}}: `RailWire 40 Mbps (till 25 Jan 2027), Sun NXT (till 24 Mar 2027)`

#### Hindi (`hi`)

```
नमस्ते {{1}}, हम {{4}} से बोल रहे हैं।

हमें {{3}} के लिए ₹{{2}} प्राप्त हुए हैं।

आपकी रसीद PDF के रूप में संलग्न है। भुगतान के लिए धन्यवाद!
```

Sample for {{3}}: `RailWire 40 Mbps (25 Jan 2027 तक), Sun NXT (24 Mar 2027 तक)`

#### Telugu (`te`)

```
నమస్కారం {{1}}, మేము {{4}} నుండి.

{{3}} కోసం ₹{{2}} అందింది.

మీ రసీదు PDF గా జతచేయబడింది. చెల్లించినందుకు ధన్యవాదాలు!
```

Sample for {{3}}: `RailWire 40 Mbps (25 Jan 2027 వరకు), Sun NXT (24 Mar 2027 వరకు)`

#### Kannada (`kn`)

```
ನಮಸ್ಕಾರ {{1}}, ನಾವು {{4}} ಇಂದ.

{{3}} ಗಾಗಿ ₹{{2}} ಸ್ವೀಕರಿಸಲಾಗಿದೆ.

ನಿಮ್ಮ ರಸೀದಿಯನ್ನು PDF ಆಗಿ ಲಗತ್ತಿಸಲಾಗಿದೆ. ಪಾವತಿಸಿದ್ದಕ್ಕೆ ಧನ್ಯವಾದಗಳು!
```

Sample for {{3}}: `RailWire 40 Mbps (25 Jan 2027 ವರೆಗೆ), Sun NXT (24 Mar 2027 ವರೆಗೆ)`

#### Malayalam (`ml`)

```
നമസ്കാരം {{1}}, ഞങ്ങൾ {{4}} ആണ്.

{{3}} എന്നതിനായി ₹{{2}} ലഭിച്ചു.

നിങ്ങളുടെ രസീത് PDF ആയി ചേർത്തിട്ടുണ്ട്. പണമടച്ചതിന് നന്ദി!
```

Sample for {{3}}: `RailWire 40 Mbps (25 Jan 2027 വരെ), Sun NXT (24 Mar 2027 വരെ)`

### Template 3: `lco_cable_due` (cable bill reminder, only when SMS is off)

Used only for operators whose SMS you switched off in Superadmin (Messages to customers → SMS off) and who have
WhatsApp to customers on. Sent on the operator's usual cable reminder days (Settings → Billing & Reminders),
instead of the SMS reminder. While SMS is on, cable reminders stay SMS.

| Variable | Filled with | Sample value |
|---|---|---|
| {{1}} | Customer name | Ravi |
| {{2}} | Operator name | Om Muruga Cable Network |
| {{3}} | Bill month | Jan 2027 |
| {{4}} | Amount due (without ₹) | 300 |
| {{5}} | Pay by (due date) | 10 Jan 2027 |
| {{6}} | How to pay: pay link if the operator takes online payments, else "pay our collection agent" | see each language |

#### Tamil (`ta`)

```
வணக்கம் {{1}}, இது உங்கள் கேபிள் டிவி ஆப்பரேட்டர் {{2}} அனுப்பும் கட்டண நினைவூட்டல்.

{{3}} மாதத்திற்கான உங்கள் கேபிள் டிவி கட்டணம் ₹{{4}}. சேனல்கள் தடையின்றி தொடர்ந்து வர, தயவுசெய்து {{5}} அன்று அல்லது அதற்கு முன் செலுத்தவும்.

{{6}}

ஏற்கனவே செலுத்தியிருந்தால், இந்தச் செய்தியைப் பொருட்படுத்த வேண்டாம். உதவிக்கு உங்கள் ஆப்பரேட்டரைத் தொடர்பு கொள்ளவும். நன்றி!
```

Sample for {{6}}: `ஆன்லைனில் செலுத்த: https://lcodesk.in/p/abcd1234ef`

#### English (`en`)

```
Hello {{1}}, this is a payment reminder from your cable TV operator {{2}}.

Your monthly cable TV bill for {{3}} is ₹{{4}}. Please pay it on or before {{5}} so that your channels keep running without any break.

{{6}}

If you have already paid, please ignore this message. For any help, contact your operator. Thank you!
```

Sample for {{6}}: `Pay online: https://lcodesk.in/p/abcd1234ef`

#### Hindi (`hi`)

```
नमस्ते {{1}}, यह आपके केबल टीवी ऑपरेटर {{2}} की ओर से भुगतान रिमाइंडर है।

{{3}} का आपका मासिक केबल टीवी बिल ₹{{4}} है। कृपया {{5}} तक या उससे पहले भुगतान करें, ताकि आपके चैनल बिना रुकावट चलते रहें।

{{6}}

अगर आप पहले ही भुगतान कर चुके हैं, तो कृपया इस संदेश को अनदेखा करें। किसी भी मदद के लिए अपने ऑपरेटर से संपर्क करें। धन्यवाद!
```

Sample for {{6}}: `ऑनलाइन भुगतान: https://lcodesk.in/p/abcd1234ef`

#### Telugu (`te`)

```
నమస్కారం {{1}}, ఇది మీ కేబుల్ టీవీ ఆపరేటర్ {{2}} నుండి చెల్లింపు రిమైండర్.

{{3}} నెలకు మీ కేబుల్ టీవీ బిల్లు ₹{{4}}. మీ ఛానెల్స్ ఆగకుండా కొనసాగడానికి దయచేసి {{5}} లోపు లేదా అంతకు ముందే చెల్లించండి.

{{6}}

మీరు ఇప్పటికే చెల్లించి ఉంటే, దయచేసి ఈ సందేశాన్ని పట్టించుకోకండి. ఏదైనా సహాయం కోసం మీ ఆపరేటర్‌ను సంప్రదించండి. ధన్యవాదాలు!
```

Sample for {{6}}: `ఆన్‌లైన్‌లో చెల్లించండి: https://lcodesk.in/p/abcd1234ef`

#### Kannada (`kn`)

```
ನಮಸ್ಕಾರ {{1}}, ಇದು ನಿಮ್ಮ ಕೇಬಲ್ ಟಿವಿ ಆಪರೇಟರ್ {{2}} ಅವರಿಂದ ಪಾವತಿ ಜ್ಞಾಪನೆ.

{{3}} ತಿಂಗಳ ನಿಮ್ಮ ಕೇಬಲ್ ಟಿವಿ ಬಿಲ್ ₹{{4}}. ನಿಮ್ಮ ಚಾನೆಲ್‌ಗಳು ನಿಲ್ಲದೆ ಮುಂದುವರಿಯಲು ದಯವಿಟ್ಟು {{5}} ಒಳಗೆ ಅಥವಾ ಅದಕ್ಕೂ ಮೊದಲು ಪಾವತಿಸಿ.

{{6}}

ನೀವು ಈಗಾಗಲೇ ಪಾವತಿಸಿದ್ದರೆ, ದಯವಿಟ್ಟು ಈ ಸಂದೇಶವನ್ನು ನಿರ್ಲಕ್ಷಿಸಿ. ಯಾವುದೇ ಸಹಾಯಕ್ಕಾಗಿ ನಿಮ್ಮ ಆಪರೇಟರ್ ಅನ್ನು ಸಂಪರ್ಕಿಸಿ. ಧನ್ಯವಾದಗಳು!
```

Sample for {{6}}: `ಆನ್‌ಲೈನ್‌ನಲ್ಲಿ ಪಾವತಿಸಿ: https://lcodesk.in/p/abcd1234ef`

#### Malayalam (`ml`)

```
നമസ്കാരം {{1}}, ഇത് നിങ്ങളുടെ കേബിൾ ടിവി ഓപ്പറേറ്റർ {{2}} അയയ്ക്കുന്ന പേയ്‌മെന്റ് ഓർമ്മപ്പെടുത്തലാണ്.

{{3}} മാസത്തെ നിങ്ങളുടെ കേബിൾ ടിവി ബിൽ ₹{{4}} ആണ്. ചാനലുകൾ തടസ്സമില്ലാതെ തുടരാൻ ദയവായി {{5}}-നോ അതിനുമുമ്പോ അടയ്ക്കുക.

{{6}}

നിങ്ങൾ ഇതിനകം പണമടച്ചിട്ടുണ്ടെങ്കിൽ, ഈ സന്ദേശം അവഗണിക്കുക. എന്തെങ്കിലും സഹായത്തിന് നിങ്ങളുടെ ഓപ്പറേറ്ററെ ബന്ധപ്പെടുക. നന്ദി!
```

Sample for {{6}}: `ഓൺലൈനായി അടയ്ക്കാം: https://lcodesk.in/p/abcd1234ef`

**Switch it on** only after all 6 languages show **Active**: add `WHATSAPP_CABLE_DUE_TEMPLATE=lco_cable_due` to the
server `backend/.env` and recreate web + scheduler. Until then, an operator with SMS off gets no cable reminders.

### After approval

1. Superadmin → Organizations → Edit operator → Messages to customers → switch on **WhatsApp to customers**.
2. The operator opens Settings → Billing & Reminders → switches on **Send customer messages on WhatsApp** and picks the broadband reminder day (1–4 days before; default 3).
3. Optional per customer: Customers → Edit → Connection → **WhatsApp language**. Empty = the customer's SMS language, else the operator's language.
4. Each WhatsApp uses 1 SMS credit from the operator (free SMS first). Cable customers get the PDF receipt on WhatsApp instead of the SMS receipt; cable reminders stay SMS, unless you switch the operator's SMS off (then `lco_cable_due` on WhatsApp). The 8 PM owner day summary (`lco_day_summary`) stays free: it never uses the operator's SMS.

How it works (code: `notifications/customer_whatsapp.py`, PDF: `billing/receipt_pdf.py`): messages go through
the SMS outbox (`channel="whatsapp"`), use 1 SMS credit each (free SMS first), keep going when the operator's SMS is
switched off (only SMS stops), are never sent twice (`dedupe_key`) and show in the SMS log. Sent only when the superadmin allowed
it (`whatsapp_customers_enabled`) AND the operator switched it on (`customer_whatsapp_enabled`).
- Receipts (cable + broadband): the scheduler makes the PDF in the customer's language, uploads it to Meta
  (`/media`, private, kept 30 days) and sends `lco_payment_receipt` with it as the Document header. It replaces
  the SMS receipt. A payment cancelled before sending is not sent.
- Broadband reminders: `whatsapp_reminder_days` (1-4, default 3) before a plan / pack ends; cable reminders stay SMS,
  except for operators with SMS off: `lco_cable_due` on the cable reminder days, no SMS fallback.
- Language: `Customer.whatsapp_language`, else SMS language, else the operator's app language.
- The same PDF: staff `GET /api/payments/<id>/receipt-pdf` (agent's WhatsApp share / download), customer
  `GET /api/customer/payments/<id>/receipt.pdf` (Download receipt in their app). Tax Invoice with CGST / SGST
  when the operator has a GSTIN.

Optional `.env`: `WHATSAPP_RENEW_TEMPLATE`, `WHATSAPP_RECEIPT_TEMPLATE`, `WHATSAPP_CABLE_DUE_TEMPLATE`, `WHATSAPP_CUSTOMER_LANGUAGES=ta,en,hi,te,kn,ml`,
`PUBLIC_SITE_URL=https://lcodesk.in`.

Check PDFs work on the server after a deploy:
`docker compose -f docker-compose.aws.yml exec web python -c "from weasyprint import HTML; print(len(HTML(string='<p>வணக்கம்</p>').write_pdf()))"`
(prints a number of bytes).

## Later: SMS
When the new DLT template is approved, the same numbers can go by SMS too (`notification_text()` is the text).

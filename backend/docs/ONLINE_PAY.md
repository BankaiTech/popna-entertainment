# Customers pay online by QR sticker

A numbered QR sticker on the back of the set-top box. The customer scans it with the phone camera, sees the
amount due and pays through Cashfree (GPay, PhonePe, any UPI app, card). The money settles to the **operator's
own bank**; LCO Desk never holds it. Code: `billing/online.py`, `billing/pay_views.py`, `billing/cashfree_partner.py`.
Tests: `tests/test_online_pay.py`.

## How it works
1. **Stickers**: Superadmin → Pay stickers → *Make* (e.g. 105) → *Print / save PDF* (A4, 21 labels a sheet,
   or send the PDF to a printing shop for rolls). Each QR = `https://lcodesk.in/p/<random code>`.
2. **Linking**: the agent opens the customer in Collect (or the owner in Customers → edit → Connection) →
   *Link sticker* → scans the QR (or types the code printed under it). One sticker per connection.
   Only the owner / manager can remove it, or mark it lost (its QR then stops working).
3. **Paying**: the page shows operator, masked name (`R*** K`), last 4 of the box and the amount due: this
   month's cable bill, or the open internet renewal. **Full amount only**, worked out by the server.
4. **Confirming**: a payment counts only when LCO Desk asks Cashfree and Cashfree says PAID for exactly that
   amount (return page, Cashfree's webhook and the scheduler every 5 minutes all ask; it is saved once).
   It becomes a normal receipt: receipt number, SMS receipt, verify QR, Receipts tab as "Online · Customer paid".
5. **Paid twice** (cash collected after the customer opened the page): refunded automatically through Cashfree;
   the customer is told on screen; the owner sees it in Receipts ("online payments refunded").
6. Online receipts can't be cancelled in the app (the money is real). Refund in Cashfree if needed.

## One-time setup

**Cashfree (after partner approval)**
1. Partner dashboard → Developers → copy the **Partner API key**.
2. Partner dashboard → Merchants → add the operator (or send them the onboarding link) → KYC → approved.
3. Copy that operator's **Merchant ID**.
4. Ask Cashfree to whitelist the domain `lcodesk.in` (return URL) for the partner account, if they ask for it.

**Server** (`backend/.env`, typed in nano, never in git or chat)
```
CASHFREE_PARTNER_API_KEY=<partner API key>
CASHFREE_PARTNER_ENV=sandbox            # production when going live
```
Then `docker compose -f docker-compose.aws.yml up -d web scheduler`.

**LCO Desk** — Superadmin → Operators → Edit the operator → *Customers pay online (QR sticker)*:
paste the **Cashfree merchant ID**, tick *Customers can pay this operator online*, Save.

## Go-live checklist (per operator)
- [ ] Sandbox: link a sticker, pay with Cashfree's test UPI, receipt + SMS arrive, money shows in sandbox.
- [ ] Sandbox: collect cash first, then pay online → refund shows in Cashfree, Receipts shows "refunded".
- [ ] `CASHFREE_PARTNER_ENV=production`, restart, pay ₹1-sized real test (a test customer with a ₹1 plan).
- [ ] Settlement reaches the operator's bank next working day.

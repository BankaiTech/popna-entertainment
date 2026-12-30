"""
WhatsApp to an operator's customers (Meta Cloud API templates, core/whatsapp.py):
  - broadband: renewal reminder a few days before a pack (main plan or OTT / IPTV add-on) ends, with a personal
    pay link (cable reminders stay SMS);
  - cable, only when the superadmin switched the operator's SMS off: the monthly bill reminder (lco_cable_due),
    on the operator's usual reminder days, with the pay link when the operator takes online payments;
  - cable and broadband: receipt when they pay (online or to an agent) with the PDF receipt attached
    (billing/receipt_pdf.py). It replaces the SMS receipt for that customer.

Messages go into the SMS outbox (SmsMessage, channel="whatsapp") and are sent by the same scheduler, so they
use the operator's free SMS / credits (1 WhatsApp = 1 SMS), keep going when the superadmin switches SMS off, are never
sent twice (dedupe_key) and show in the SMS log. Only when the superadmin switched on
Organization.whatsapp_customers_enabled for that operator. Templates (Meta) in docs/NOTIFICATIONS.md.
"""
import logging
from collections import namedtuple
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.utils import timezone

from core.daily_summary import inr

from .models import SmsMessage

log = logging.getLogger(__name__)
Result = namedtuple("Result", "ok provider_ref error")


def _day(d):
    return f"{d.day} {d:%b %Y}"


# The words around the dates inside a template value, in the template's language.
_TILL = {"ta": "{d} வரை", "en": "till {d}", "hi": "{d} तक", "te": "{d} వరకు", "kn": "{d} ವರೆಗೆ",
         "ml": "{d} വരെ"}
_ENDS = {"ta": "{d} அன்று முடிகிறது", "en": "ends {d}", "hi": "{d} को खत्म", "te": "{d}న ముగుస్తుంది",
         "kn": "{d} ರಂದು ಮುಗಿಯುತ್ತದೆ", "ml": "{d}-ന് അവസാനിക്കും"}


def _word(table, lang, d):
    return table.get(lang, table["en"]).format(d=_day(d))


def allowed_languages():
    return [x.strip() for x in settings.WHATSAPP_CUSTOMER_LANGUAGES.split(",") if x.strip()] or ["ta"]


def apply_to_all(org, user, *, language, switch_on, include_opted_out, platform):
    """One operator's customers: one WhatsApp language for all (each customer's own choice is cleared, so new
    customers follow it too) and, with switch_on, WhatsApp switched on for the operator. include_opted_out also
    switches messages back on for broadband customers who had them off. platform = the app owner (may also allow
    WhatsApp for the operator)."""
    from django.db import transaction
    from rest_framework.exceptions import ValidationError

    from core.models import AuditLog
    from customers.models import Customer

    if language not in allowed_languages():
        raise ValidationError({"language": "Choose a language the WhatsApp templates are approved in."})
    fields = ["customer_whatsapp_language"]
    if switch_on:
        if platform:
            org.whatsapp_customers_enabled = True
            fields.append("whatsapp_customers_enabled")
        elif not org.whatsapp_customers_enabled:
            raise ValidationError({"detail": "WhatsApp to customers is not allowed for your account yet. Contact LCO Desk."})
        org.customer_whatsapp_enabled = True
        fields.append("customer_whatsapp_enabled")
    with transaction.atomic():
        org.customer_whatsapp_language = language
        org.save(update_fields=fields)
        customers = Customer.objects.filter(organization=org)
        changed = customers.exclude(whatsapp_language="").update(whatsapp_language="")
        opted_in = 0
        if switch_on and include_opted_out:
            opted_in = customers.filter(plan__category="internet", sms_opt_in=False).update(sms_opt_in=True)
        AuditLog.objects.create(organization=org, user=user, action="whatsapp_customers_apply_all", entity="Organization",
                                entity_id=str(org.pk), details={"language": language, "switch_on": str(bool(switch_on)),
                                                                "cleared_own_language": str(changed), "opted_in": str(opted_in)})
    return summary(org) | {"cleared_own_language": changed, "opted_in": opted_in}


def summary(org):
    """For the "Apply to all customers" dialog."""
    from customers.models import Customer

    customers = Customer.objects.filter(organization=org)
    return {
        "language": org.customer_whatsapp_language, "languages": allowed_languages(),
        "allowed": org.whatsapp_customers_enabled, "on": org.customer_whatsapp_on(),
        "customers": customers.count(),
        "own_language": customers.exclude(whatsapp_language="").count(),
        "opted_out": customers.filter(plan__category="internet", sms_opt_in=False).count(),
    }


def _language(customer):
    """The customer's own WhatsApp language (Customers -> Edit), else the operator's customer WhatsApp language
    (Settings), else their SMS language, else the operator's app language. Only languages the templates are
    approved in (WHATSAPP_CUSTOMER_LANGUAGES)."""
    allowed = allowed_languages()
    org = customer.organization
    for lang in (customer.whatsapp_language, org.customer_whatsapp_language, customer.sms_language,
                 (org.app_language or "")[:2], org.sms_language):
        if lang and lang in allowed:
            return lang
    return allowed[0]


def wants_whatsapp_receipt(customer):
    """PDF receipt on WhatsApp instead of the SMS receipt: cable and broadband, when the operator has it on."""
    org = customer.organization
    return bool(org.customer_whatsapp_on() and customer.mobile and customer.status == customer.Status.ACTIVE
                and (customer.is_cable or customer.sms_opt_in))  # cable SMS has no opt-out either


def wants_whatsapp_cable_due(customer):
    """Cable bill reminder on WhatsApp: only when SMS is switched off for the operator (with SMS on, cable reminders
    stay SMS) and the template is approved and set on the server."""
    return bool(settings.WHATSAPP_CABLE_DUE_TEMPLATE and customer.is_cable
                and not customer.organization.sms_enabled and wants_whatsapp_receipt(customer))


# {{6}} of lco_cable_due: how to pay. A pay link only when the operator takes online payments.
_PAY_ONLINE = {"ta": "ஆன்லைனில் செலுத்த: {link}", "en": "Pay online: {link}", "hi": "ऑनलाइन भुगतान: {link}",
               "te": "ఆన్‌లైన్‌లో చెల్లించండి: {link}", "kn": "ಆನ್‌ಲೈನ್‌ನಲ್ಲಿ ಪಾವತಿಸಿ: {link}",
               "ml": "ഓൺലൈനായി അടയ്ക്കാം: {link}"}
_PAY_AGENT = {"ta": "எங்கள் வசூல் பணியாளரிடம் செலுத்தலாம்.", "en": "You can pay our collection agent.",
              "hi": "आप हमारे कलेक्शन एजेंट को भुगतान कर सकते हैं।", "te": "మా వసూలు ఏజెంట్‌కు చెల్లించవచ్చు.",
              "kn": "ನಮ್ಮ ವಸೂಲಿ ಏಜೆಂಟ್‌ಗೆ ಪಾವತಿಸಬಹುದು.", "ml": "ഞങ്ങളുടെ കളക്ഷൻ ഏജന്റിന് അടയ്ക്കാം."}


def queue_cable_due(customer, bill, stage):
    """One cable bill reminder per bill and reminder stage (same stages as the SMS reminder). True = queued now."""
    from billing.online import operator_ready

    org = customer.organization
    lang = _language(customer)
    how = (_PAY_ONLINE.get(lang, _PAY_ONLINE["en"]).format(link=pay_link(customer)) if operator_ready(org)
           else _PAY_AGENT.get(lang, _PAY_AGENT["en"]))
    params = [customer.name, org.name, f"{bill.period:%b %Y}", inr(bill.balance), _day(bill.due_date), how]
    preview = f"Cable bill {bill.period:%b %Y}: Rs.{inr(bill.balance)} due {_day(bill.due_date)}. {how}"
    key = f"wa-due:{bill.id}:{stage}"
    if SmsMessage.objects.filter(dedupe_key=key).exists():
        return False
    _queue(customer, kind=SmsMessage.Kind.DUE_REMINDER, template=settings.WHATSAPP_CABLE_DUE_TEMPLATE,
           params=params, preview=preview, dedupe_key=key, bill=bill)
    return True


def wants_whatsapp(customer):
    """Broadband renewal reminders on WhatsApp (instead of SMS)."""
    return bool(wants_whatsapp_receipt(customer) and not customer.is_cable and customer.sms_opt_in)


def pay_link(customer, sticker_code=None):
    """lcodesk.in/p/<code>: the customer's QR sticker code, else a personal code made now.
    sticker_code: already looked up by the caller (lists), so no query here."""
    from billing.models import PaySticker, new_sticker_code

    if sticker_code is None:
        sticker_code = (PaySticker.objects.filter(customer=customer, is_void=False)
                        .values_list("code", flat=True).first())
    if sticker_code:
        code = sticker_code
    else:
        if not customer.pay_code:
            for _ in range(10):
                # 12 characters: sticker codes are 10, so a personal link can never clash with a sticker printed later.
                c = new_sticker_code() + new_sticker_code()[:2]
                if not type(customer).objects.filter(pay_code=c).exists():
                    customer.pay_code = c
                    customer.save(update_fields=["pay_code", "updated_at"])
                    break
        code = customer.pay_code
    return f"{settings.PUBLIC_SITE_URL}/p/{code}"


def _queue(customer, *, kind, template, params, preview, dedupe_key, payment=None, bill=None):
    msg, _ = SmsMessage.objects.get_or_create(
        dedupe_key=dedupe_key,
        defaults={"organization_id": customer.organization_id, "kind": kind, "channel": "whatsapp",
                  "customer": customer, "recipient_name": customer.name, "to_mobile": customer.mobile,
                  "language": _language(customer), "template_id": template, "params": params,
                  "body": preview[:1000], "payment": payment, "bill": bill},
    )
    return msg


def queue_customer_whatsapp_receipt(payments):
    """After a payment (or several packs paid together): ONE WhatsApp with the total and the PDF receipt."""
    payments = [p for p in payments if p.amount > 0]
    if not payments:
        return None
    first = payments[0]
    customer = first.customer
    if not wants_whatsapp_receipt(customer):
        return None
    from billing.packs import plan_label

    total = sum((p.amount for p in payments), Decimal(0))
    lang = _language(customer)
    items = []
    for p in payments:
        bill = p.bill
        if customer.is_cable:
            items.append(f"{plan_label(customer.plan)} ({bill.period:%b %Y})")
            continue
        if bill.addon_id:
            name, until = plan_label(bill.addon.plan), bill.renewed_to or bill.addon.valid_until
        else:
            name, until = plan_label(customer.plan), bill.renewed_to or customer.valid_until
        items.append(f"{name} ({_word(_TILL, lang, until)})" if until and bill.status == "paid" else name)
    org = customer.organization
    params = [customer.name, inr(total), ", ".join(items), org.name]
    preview = f"Received Rs.{inr(total)} for {', '.join(items)}. PDF receipt {first.receipt_no} attached."
    return _queue(customer, kind=SmsMessage.Kind.PAYMENT_RECEIPT, template=settings.WHATSAPP_RECEIPT_TEMPLATE,
                  params=params, preview=preview, dedupe_key=f"wa-receipt:{first.id}", payment=first)


def queue_renew_reminders(today=None):
    """Daily: broadband packs ending within the operator's WhatsApp reminder days (1-4, default 3; not yet paid)
    -> one WhatsApp per customer listing them, with the pay link. Once per pack end date (dedupe_key)."""
    from django.db.models import Q

    from billing.packs import packs as list_packs
    from customers.models import Customer
    from orgs.models import Organization

    today = today or timezone.localdate()
    queued = 0
    orgs = Organization.objects.filter(status=Organization.Status.ACTIVE, whatsapp_customers_enabled=True,
                                       customer_whatsapp_enabled=True)
    for org in orgs:
        window_end = today + timedelta(days=org.whatsapp_reminder_days)
        ending = Q(valid_until__range=(today, window_end)) | Q(
            addons__is_active=True, addons__valid_until__range=(today, window_end))
        customers = (Customer.objects.filter(organization=org, status=Customer.Status.ACTIVE,
                                             plan__category="internet", sms_opt_in=True)
                     .filter(ending).exclude(mobile="").distinct().select_related("plan", "organization"))
        for customer in customers:
            due = [i for i in list_packs(customer, today)
                   if i["payable"] and i["valid_until"] and today <= i["valid_until"] <= window_end]
            if not due:
                continue
            key = ",".join(f"{i['key']}@{i['valid_until']:%Y%m%d}" for i in due)
            total = sum((i["amount"] for i in due), Decimal(0))
            lang = _language(customer)
            names = ", ".join(f"{i['name']} ({_word(_ENDS, lang, i['valid_until'])})" for i in due)
            link = pay_link(customer)
            params = [customer.name, names, inr(total), org.name, link]
            preview = f"{names}. Renew Rs.{inr(total)}: {link}"
            _, made = SmsMessage.objects.get_or_create(
                dedupe_key=f"wa-renew:{customer.id}:{key}"[:150],
                defaults={"organization_id": org.id, "kind": SmsMessage.Kind.DUE_REMINDER, "channel": "whatsapp",
                          "customer": customer, "recipient_name": customer.name, "to_mobile": customer.mobile,
                          "language": lang, "template_id": settings.WHATSAPP_RENEW_TEMPLATE,
                          "params": params, "body": preview[:1000]})
            queued += int(made)
    return queued


def send(msg):
    """Called by the SMS outbox for channel="whatsapp" rows. Same Result shape as an SMS gateway."""
    from billing import receipt_pdf
    from core.whatsapp import WhatsAppError, send_template, upload_pdf

    if not msg.organization.customer_whatsapp_on():
        return Result(False, "", "WhatsApp to customers is switched off for this operator.")
    document = None
    try:
        if msg.template_id == settings.WHATSAPP_RECEIPT_TEMPLATE:
            # The receipt template has a Document header: make the PDF now (scheduler, one at a time) and
            # upload it privately to Meta. A cancelled payment is not sent at all.
            if msg.payment_id is None or msg.payment.status != msg.payment.Status.VALID:
                return Result(False, "", "Payment was cancelled.")
            pdf = receipt_pdf.render(msg.payment, msg.language)
            name = receipt_pdf.filename(msg.payment)
            document = (upload_pdf(pdf, name), name)
        ref = send_template(msg.to_mobile, msg.template_id, msg.language, msg.params or [], document=document,
                            track=(msg.organization_id, msg.kind))
    except receipt_pdf.PdfUnavailable as exc:
        log.error("receipt PDF unavailable: %s", exc)
        return Result(False, "", "Receipt PDF could not be made on the server.")
    except WhatsAppError as exc:
        return Result(False, "", str(exc))
    return Result(True, ref, "")

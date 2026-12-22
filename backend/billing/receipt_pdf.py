"""
PDF receipt for a payment (or several packs paid together), in the customer's language.

The same PDF is: attached to the WhatsApp receipt (notifications/customer_whatsapp.py), shared by the agent from
the collect screen, and downloaded by the customer in their app. When the operator has a GSTIN it is a
"Tax Invoice" with taxable value + CGST / SGST from the plan's GST rate (prices include GST).

Privacy: full name (it goes only to the customer / their staff), mobile shown as last 4 digits only.
Rendered with WeasyPrint + Noto fonts (Tamil, Telugu, Kannada, Malayalam and Hindi letters shape correctly).
"""
from decimal import ROUND_HALF_UP, Decimal

from django.conf import settings
from django.template.loader import render_to_string
from django.utils import timezone
from django.utils.safestring import mark_safe

from .models import Payment

LANGS = ("ta", "en", "hi", "te", "kn", "ml")

LABELS = {
    "en": {"receipt": "Payment Receipt", "tax_invoice": "Tax Invoice", "no": "Receipt No.", "date": "Date",
           "customer": "Customer", "mobile": "Mobile", "box": "Box / Device ID", "item": "Plan / Pack",
           "amount": "Amount", "month": "Month", "valid_till": "Valid till", "taxable": "Taxable value",
           "cgst": "CGST", "sgst": "SGST", "total": "Total paid", "paid_by": "Paid by", "collected_by": "Collected by",
           "balance": "Balance due", "discount": "Discount", "thanks": "Thank you for your payment!",
           "check": "Scan to check this receipt", "cancelled": "CANCELLED", "phone": "Phone",
           "cash": "Cash", "upi": "UPI", "card": "Card", "other": "Other", "online": "Online"},
    "ta": {"receipt": "பணம் பெற்ற ரசீது", "tax_invoice": "வரி விலைப்பட்டியல் (Tax Invoice)", "no": "ரசீது எண்",
           "date": "தேதி", "customer": "வாடிக்கையாளர்", "mobile": "மொபைல்", "box": "பாக்ஸ் / சாதன எண்",
           "item": "திட்டம் / பேக்", "amount": "தொகை", "month": "மாதம்", "valid_till": "செல்லுபடி வரை",
           "taxable": "வரிக்குட்பட்ட மதிப்பு", "cgst": "CGST", "sgst": "SGST", "total": "செலுத்திய மொத்தம்",
           "paid_by": "செலுத்திய முறை", "collected_by": "வசூலித்தவர்", "balance": "நிலுவைத் தொகை",
           "discount": "தள்ளுபடி", "thanks": "பணம் செலுத்தியதற்கு நன்றி!", "check": "இந்த ரசீதைச் சரிபார்க்க ஸ்கேன் செய்யுங்கள்",
           "cancelled": "ரத்து செய்யப்பட்டது", "phone": "தொலைபேசி", "cash": "ரொக்கம்", "upi": "UPI",
           "card": "கார்டு", "other": "பிற", "online": "ஆன்லைன்"},
    "hi": {"receipt": "भुगतान रसीद", "tax_invoice": "टैक्स इनवॉइस", "no": "रसीद नं.", "date": "तारीख",
           "customer": "ग्राहक", "mobile": "मोबाइल", "box": "बॉक्स / डिवाइस आईडी", "item": "प्लान / पैक",
           "amount": "राशि", "month": "महीना", "valid_till": "तक मान्य", "taxable": "कर योग्य मूल्य",
           "cgst": "CGST", "sgst": "SGST", "total": "कुल भुगतान", "paid_by": "भुगतान का तरीका",
           "collected_by": "वसूलकर्ता", "balance": "बकाया राशि", "discount": "छूट",
           "thanks": "भुगतान के लिए धन्यवाद!", "check": "इस रसीद की जांच के लिए स्कैन करें", "cancelled": "रद्द",
           "phone": "फ़ोन", "cash": "नकद", "upi": "UPI", "card": "कार्ड", "other": "अन्य", "online": "ऑनलाइन"},
    "te": {"receipt": "చెల్లింపు రసీదు", "tax_invoice": "ట్యాక్స్ ఇన్‌వాయిస్", "no": "రసీదు నం.", "date": "తేదీ",
           "customer": "కస్టమర్", "mobile": "మొబైల్", "box": "బాక్స్ / డివైస్ ఐడి", "item": "ప్లాన్ / ప్యాక్",
           "amount": "మొత్తం", "month": "నెల", "valid_till": "వరకు చెల్లుతుంది", "taxable": "పన్ను విధించదగిన విలువ",
           "cgst": "CGST", "sgst": "SGST", "total": "చెల్లించిన మొత్తం", "paid_by": "చెల్లింపు విధానం",
           "collected_by": "వసూలు చేసినవారు", "balance": "బాకీ మొత్తం", "discount": "తగ్గింపు",
           "thanks": "చెల్లించినందుకు ధన్యవాదాలు!", "check": "ఈ రసీదును తనిఖీ చేయడానికి స్కాన్ చేయండి",
           "cancelled": "రద్దు చేయబడింది", "phone": "ఫోన్", "cash": "నగదు", "upi": "UPI", "card": "కార్డ్",
           "other": "ఇతర", "online": "ఆన్‌లైన్"},
    "kn": {"receipt": "ಪಾವತಿ ರಸೀದಿ", "tax_invoice": "ಟ್ಯಾಕ್ಸ್ ಇನ್‌ವಾಯ್ಸ್", "no": "ರಸೀದಿ ಸಂಖ್ಯೆ", "date": "ದಿನಾಂಕ",
           "customer": "ಗ್ರಾಹಕ", "mobile": "ಮೊಬೈಲ್", "box": "ಬಾಕ್ಸ್ / ಸಾಧನ ಐಡಿ", "item": "ಪ್ಲಾನ್ / ಪ್ಯಾಕ್",
           "amount": "ಮೊತ್ತ", "month": "ತಿಂಗಳು", "valid_till": "ವರೆಗೆ ಮಾನ್ಯ", "taxable": "ತೆರಿಗೆಗೆ ಒಳಪಡುವ ಮೌಲ್ಯ",
           "cgst": "CGST", "sgst": "SGST", "total": "ಪಾವತಿಸಿದ ಒಟ್ಟು", "paid_by": "ಪಾವತಿ ವಿಧಾನ",
           "collected_by": "ವಸೂಲಿ ಮಾಡಿದವರು", "balance": "ಬಾಕಿ ಮೊತ್ತ", "discount": "ರಿಯಾಯಿತಿ",
           "thanks": "ಪಾವತಿಸಿದ್ದಕ್ಕೆ ಧನ್ಯವಾದಗಳು!", "check": "ಈ ರಸೀದಿ ಪರಿಶೀಲಿಸಲು ಸ್ಕ್ಯಾನ್ ಮಾಡಿ",
           "cancelled": "ರದ್ದುಗೊಳಿಸಲಾಗಿದೆ", "phone": "ಫೋನ್", "cash": "ನಗದು", "upi": "UPI", "card": "ಕಾರ್ಡ್",
           "other": "ಇತರೆ", "online": "ಆನ್‌ಲೈನ್"},
    "ml": {"receipt": "പേയ്മെന്റ് രസീത്", "tax_invoice": "ടാക്സ് ഇൻവോയ്സ്", "no": "രസീത് നം.", "date": "തീയതി",
           "customer": "ഉപഭോക്താവ്", "mobile": "മൊബൈൽ", "box": "ബോക്സ് / ഉപകരണ ഐഡി", "item": "പ്ലാൻ / പാക്ക്",
           "amount": "തുക", "month": "മാസം", "valid_till": "വരെ സാധുത", "taxable": "നികുതി ബാധകമായ മൂല്യം",
           "cgst": "CGST", "sgst": "SGST", "total": "അടച്ച ആകെ തുക", "paid_by": "അടച്ച രീതി",
           "collected_by": "പിരിച്ചത്", "balance": "ബാക്കി തുക", "discount": "കിഴിവ്",
           "thanks": "പണമടച്ചതിന് നന്ദി!", "check": "ഈ രസീത് പരിശോധിക്കാൻ സ്കാൻ ചെയ്യുക",
           "cancelled": "റദ്ദാക്കി", "phone": "ഫോൺ", "cash": "പണം", "upi": "UPI", "card": "കാർഡ്",
           "other": "മറ്റുള്ളവ", "online": "ഓൺലൈൻ"},
}

TWO = Decimal("0.01")


def receipt_language(customer):
    """WhatsApp / receipt language: the customer's WhatsApp language, else SMS language, else the operator's."""
    org = customer.organization
    for lang in (customer.whatsapp_language, customer.sms_language, (org.app_language or "")[:2], org.sms_language):
        if lang in LANGS:
            return lang
    return "ta"


def group_of(payment):
    """The payments printed together: every pack paid in one go (same group_ref), else just this one."""
    if payment.group_ref:
        return list(Payment.objects.filter(organization_id=payment.organization_id, group_ref=payment.group_ref)
                    .select_related("bill__addon__plan", "customer__plan", "collected_by").order_by("id"))
    return [payment]


def filename(payment):
    return f"Receipt-{payment.receipt_no}.pdf".replace("/", "-").replace(" ", "")


def _day(d):
    return f"{d.day} {d:%b %Y}" if d else ""


def _money(v):
    v = Decimal(v or 0).quantize(TWO, rounding=ROUND_HALF_UP)
    return f"{v:,.2f}"


def _line(p, customer):
    bill = p.bill
    plan = bill.addon.plan if bill.addon_id else customer.plan
    name = f"{plan.provider} {plan.name}".strip() if plan.provider else plan.name
    detail = ""
    if customer.is_cable:
        detail = ("month", f"{bill.period:%b %Y}")
    elif bill.status == "paid":
        until = bill.renewed_to
        if until is None:  # paid before end dates were stored on the bill
            until = (bill.addon.valid_until if bill.addon_id else customer.valid_until)
        detail = ("valid_till", _day(until)) if until else ""
    rate = Decimal(plan.gst_rate or 0)
    return {"name": name, "detail": detail, "amount": Decimal(p.amount), "discount": Decimal(p.discount),
            "rate": rate, "balance": Decimal(p.balance_after or 0), "cancelled": p.status == Payment.Status.CANCELLED}


def context(payment, lang=None):
    customer = payment.customer
    org = payment.organization
    lang = lang if lang in LANGS else receipt_language(customer)
    t = {**LABELS["en"], **LABELS[lang]}
    group = group_of(payment)
    valid = [p for p in group if p.status == Payment.Status.VALID]
    shown = valid or group
    lines = [_line(p, customer) for p in shown]
    total = sum((ln["amount"] for ln in lines), Decimal(0))
    gstin = (org.gstin or "").strip()
    tax = None
    if gstin:
        # Prices include GST: split each line's amount into taxable value + tax at its plan's rate.
        taxable = cgst = sgst = Decimal(0)
        for ln in lines:
            base = (ln["amount"] * 100 / (100 + ln["rate"])).quantize(TWO, rounding=ROUND_HALF_UP)
            gst = ln["amount"] - base
            half = (gst / 2).quantize(TWO, rounding=ROUND_HALF_UP)
            taxable += base
            cgst += half
            sgst += gst - half
        rates = sorted({ln["rate"] for ln in lines if ln["rate"]})
        half_rate = " / ".join(f"{(r / 2).normalize()}%" for r in rates) if rates else "0%"
        tax = {"taxable": _money(taxable), "cgst": _money(cgst), "sgst": _money(sgst), "half_rate": half_rate}
    first = shown[0]
    when = timezone.localtime(first.offline_collected_at or first.collected_at)
    mobile = (customer.mobile or "")[-4:]
    box = (customer.stb_number or customer.box_number or "")
    method = first.method
    verify = f"{settings.PUBLIC_SITE_URL.rstrip('/')}/r/{first.verify_code}" if first.verify_code else ""
    qr = ""
    if verify:
        import segno

        qr = mark_safe(segno.make(verify, error="m").svg_inline(scale=3, border=1))  # noqa: S308 - our own SVG
    balance = sum((ln["balance"] for ln in lines), Decimal(0)) if customer.is_cable else Decimal(0)
    return {
        "t": t, "lang": lang, "org": org, "gstin": gstin, "tax": tax,
        "title": t["tax_invoice"] if gstin else t["receipt"],
        "receipt_nos": ", ".join(p.receipt_no for p in shown),
        "date": f"{when.day} {when:%b %Y, %I:%M %p}",
        "customer_name": customer.name, "mobile": f"•••••• {mobile}" if mobile else "",
        "box": f"•••• {box[-4:]}" if len(box) > 4 else box,
        "lines": [{**ln, "amount": _money(ln["amount"]), "discount": _money(ln["discount"]) if ln["discount"] else "",
                   "detail_label": t[ln["detail"][0]] if ln["detail"] else "",
                   "detail_value": ln["detail"][1] if ln["detail"] else ""} for ln in lines],
        "total": _money(total), "method": t.get(method, method.upper()),
        "collected_by": (first.collected_by.display_name if first.collected_by_id else ""),
        "balance": _money(balance) if balance > 0 else "",
        "cancelled": not valid, "verify": verify, "qr": qr,
    }


class PdfUnavailable(Exception):
    pass


def render(payment, lang=None):
    """PDF bytes. One page (A5). Raises PdfUnavailable when the PDF libraries are missing on this server."""
    try:
        from weasyprint import HTML
    except (ImportError, OSError) as exc:  # Pango / fonts not installed (see Dockerfile)
        raise PdfUnavailable(str(exc)) from exc
    html = render_to_string("billing/receipt_pdf.html", context(payment, lang))
    # url_fetcher refuses everything: the receipt never loads anything from outside (no SSRF via data).
    return HTML(string=html, base_url=None, url_fetcher=_no_fetch).write_pdf()


def _no_fetch(url, *args, **kwargs):
    raise ValueError("external resources are not allowed in receipts")


def response(payment, lang=None, *, inline=False):
    """HttpResponse with the PDF (attachment), or 503 when PDFs can't be made here."""
    import logging

    from django.http import HttpResponse, JsonResponse

    try:
        pdf = render(payment, lang)
    except PdfUnavailable as exc:
        logging.getLogger(__name__).error("receipt PDF unavailable: %s", exc)
        return JsonResponse({"detail": "Receipt PDF is not available right now. Please try again later."}, status=503)
    resp = HttpResponse(pdf, content_type="application/pdf")
    resp["Content-Disposition"] = f'{"inline" if inline else "attachment"}; filename="{filename(payment)}"'
    resp["Cache-Control"] = "private, no-store"
    resp["X-Content-Type-Options"] = "nosniff"
    return resp

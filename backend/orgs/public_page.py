"""
Public business page of an operator: lcodesk.in/o/<code> (frontend src/pages/OperatorPage.tsx).

Payment gateways (Cashfree KYC) check that the merchant's website shows its legal / trade name, contact details,
prices and policies. Only what the operator publishes anyway: name, legal name, business address, contact phone and
email, GSTIN, active plans with prices. Nothing about customers. Off unless the platform admin turns it on.
"""
from django.shortcuts import get_object_or_404
from rest_framework.decorators import api_view, authentication_classes, permission_classes, throttle_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from billing.pay_views import PageThrottle
from customers.models import Plan

from .models import Organization


@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
@throttle_classes([PageThrottle])
def operator_page(request, code):
    org = get_object_or_404(Organization, code__iexact=code[:20], public_page_enabled=True,
                            status=Organization.Status.ACTIVE)
    plans = Plan.objects.filter(organization=org, is_active=True).order_by("category", "price")[:60]
    categories = sorted({p.category for p in plans})
    return Response({
        "code": org.code,
        "name": org.name,
        "legal_name": org.legal_name,
        "address": org.business_address,
        "phone": org.contact_phone or org.owner_mobile,
        "email": org.contact_email,
        "gstin": org.gstin,
        "services": categories,
        "online_payments": bool(org.online_pay_enabled),
        "plans": [{"provider": p.provider, "name": p.name, "category": p.category,
                   "price": str(p.price_with_gst or p.price), "gst_included": bool(p.price_with_gst)} for p in plans],
    })

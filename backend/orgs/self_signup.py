"""
Self sign-up: the public "Get started" form makes the operator account and its owner login at once.

    POST /api/signup/account   {name, mobile, email?, business_name, city, service, customer_count?, language?,
                                password, website (hidden trap)}   → {"username": "<mobile>"}

The account is LOCKED until the first plan payment: subscription ended yesterday + awaiting_first_payment, so
every operator API answers "Choose a plan and pay to start" (core.mixins.require_org) and only the renew screen
works. A successful online payment (Cashfree / PayU, confirmed with the gateway) switches it on at once
(billing.approve_payment → first_payment_done). Nobody types an OTP: the payment is the check. Accounts still
unpaid after 7 days are deleted (delete_unpaid_signups, daily). The owner logs in with their mobile number.

Rate limited per IP (scope "signup"), a hidden field catches bots, one account per mobile number.
"""
import logging
import re
from datetime import timedelta

from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.db.models import ProtectedError
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.decorators import api_view, permission_classes, throttle_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle

from core.audit import audit
from core.permissions import Roles
from core.validators import APP_LANGUAGES, normalize_mobile, validate_indian_mobile

from . import signup_notify
from .models import Organization, PlatformPayment, SignupRequest

log = logging.getLogger(__name__)

UNPAID_DAYS = 7
LANGS = {code for code, _ in APP_LANGUAGES}


class SignupThrottle(ScopedRateThrottle):
    scope = "signup"


class SelfSignupSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=100)
    mobile = serializers.CharField(max_length=15)
    email = serializers.EmailField(required=False, allow_blank=True, default="")
    business_name = serializers.CharField(max_length=150)
    city = serializers.CharField(max_length=100)
    service = serializers.ChoiceField(choices=SignupRequest.Service.choices, default=SignupRequest.Service.CABLE)
    customer_count = serializers.ChoiceField(choices=SignupRequest.Size.choices, required=False, allow_blank=True,
                                             default="")
    language = serializers.CharField(max_length=5, required=False, allow_blank=True, default="")
    password = serializers.CharField(max_length=128, trim_whitespace=False, write_only=True)
    website = serializers.CharField(required=False, allow_blank=True, default="")  # hidden trap field

    def validate_name(self, value):
        value = value.strip()
        if len(value) < 2:
            raise serializers.ValidationError("Enter your name.")
        return value

    def validate_business_name(self, value):
        value = value.strip()
        if len(value) < 2:
            raise serializers.ValidationError("Enter your business name.")
        return value

    def validate_city(self, value):
        value = value.strip()
        if len(value) < 2:
            raise serializers.ValidationError("Enter your town or city.")
        return value

    def validate_mobile(self, value):
        mobile = normalize_mobile(value)
        try:
            validate_indian_mobile(mobile)
        except DjangoValidationError as e:
            raise serializers.ValidationError(e.messages) from None
        return mobile

    def validate_language(self, value):
        return value if value in LANGS else ""

    def validate(self, attrs):
        from accounts.models import User

        mobile = attrs["mobile"]
        if attrs.get("website"):
            return attrs  # bot: the view pretends it worked
        if (User.objects.filter(username__iexact=mobile).exists()
                or Organization.objects.filter(owner_mobile=mobile).exists()):
            raise serializers.ValidationError({"mobile": "This mobile number already has an LCO Desk account. "
                                                         "Log in, or contact LCO Desk if you forgot the password."})
        try:
            validate_password(attrs["password"], User(username=mobile, name=attrs.get("name", "")))
        except DjangoValidationError as e:
            raise serializers.ValidationError({"password": e.messages}) from None
        return attrs


def new_code(business_name):
    """Receipt-number code from the business name: 'Shree Shyam Fiber Net' → SHREE01 (unique, never DEMO…)."""
    letters = re.sub(r"[^A-Z]", "", business_name.upper())[:5] or "LCO"
    if letters.startswith("DEMO"):
        letters = "LCO" + letters[4:]
    n = 1
    while Organization.objects.filter(code=f"{letters}{n:02d}").exists():
        n += 1
    return f"{letters}{n:02d}"


@api_view(["POST"])
@permission_classes([AllowAny])
@throttle_classes([SignupThrottle])
def create_account(request):
    from accounts.models import User

    form = SelfSignupSerializer(data=request.data)
    form.is_valid(raise_exception=True)
    data = form.validated_data
    if data.get("website"):
        return Response({"username": data["mobile"]}, status=status.HTTP_201_CREATED)  # bot: nothing saved
    lang = data["language"]
    yesterday = timezone.localdate() - timedelta(days=1)
    with transaction.atomic():
        org = Organization.objects.create(
            name=data["business_name"], code=new_code(data["business_name"]), status=Organization.Status.ACTIVE,
            subscription_start=None, subscription_end=yesterday, awaiting_first_payment=True,
            owner_mobile=data["mobile"], contact_phone=data["mobile"], contact_email=data["email"],
            business_address=data["city"], app_language=lang, sms_language="ta" if lang == "ta" else "en",
        )
        user = User(username=data["mobile"], name=data["name"], role=Roles.OWNER, organization=org,
                    mobile=data["mobile"], language=lang)
        user.set_password(data["password"])
        user.save()
        signup = SignupRequest.objects.create(
            name=data["name"], mobile=data["mobile"], email=data["email"], business_name=data["business_name"],
            city=data["city"], service=data["service"], customer_count=data["customer_count"], language=lang,
            notes=f"Signed up by themselves: account {org.code} made, waiting for the first payment.")
        audit(user, "self_signup", org, code=org.code, service=data["service"])
    signup_notify.notify(signup)
    return Response({"username": user.username, "code": org.code}, status=status.HTTP_201_CREATED)


def first_payment_done(org, payment):
    """Called inside approve_payment when a self sign-up pays its first plan."""
    SignupRequest.objects.filter(mobile=org.owner_mobile, status__in=[
        SignupRequest.Status.NEW, SignupRequest.Status.CONTACTED]).update(status=SignupRequest.Status.JOINED)
    audit(None, "self_signup_paid", org, amount=str(payment.amount), months=payment.quantity)


def delete_unpaid_signups(now=None):
    """Self sign-ups that never paid within 7 days: delete the account and its logins (daily job).
    An online payment still open, or a UPI payment waiting for the app owner's check, keeps the account."""
    from accounts.models import User

    now = now or timezone.now()
    stale = Organization.objects.filter(awaiting_first_payment=True, created_at__lt=now - timedelta(days=UNPAID_DAYS))
    deleted = 0
    for org in stale:
        if PlatformPayment.objects.filter(organization=org, status__in=[
                PlatformPayment.Status.CREATED, PlatformPayment.Status.PENDING, PlatformPayment.Status.APPROVED]).exists():
            continue
        code, mobile = org.code, org.owner_mobile
        try:
            with transaction.atomic():
                User.objects.filter(organization=org).delete()
                org.delete()
        except ProtectedError:
            log.warning("Unpaid sign-up %s has data that blocks deleting it; left in place", code)
            continue
        SignupRequest.objects.filter(mobile=mobile, status=SignupRequest.Status.NEW).update(
            notes=f"Account {code} deleted: not paid within {UNPAID_DAYS} days.")
        deleted += 1
    return deleted

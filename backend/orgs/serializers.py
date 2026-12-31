import calendar
from datetime import date

from django.conf import settings
from django.contrib.auth.password_validation import validate_password
from django.db import transaction
from django.utils import timezone
from rest_framework import serializers

from core.permissions import Roles
from core.validators import normalize_mobile

from . import smsname
from .models import Distributor, Organization, PlatformPayment, SignupRequest

OWNER_EDITABLE = [
    "business_address", "gstin", "contact_phone", "contact_email", "upi_id", "upi_payee_name",
    "owner_mobile", "extra_alert_mobiles", "sms_display_name", "sms_language", "default_due_day", "reminder_days_before",
    "second_reminder_days_before",
    "internet_reminders_enabled", "internet_payment_sms_enabled", "owner_alert_mode", "tracking_enabled",
    "require_gps_for_collection", "require_checkin_for_collection",
    "customer_whatsapp_enabled", "whatsapp_reminder_days", "customer_whatsapp_language",
]
# Only the platform admin (app owner) may change these.
PLATFORM_CONTROLLED = [
    "status", "distributor", "subscription_start", "subscription_end", "allowed_modules",
    "allowed_settings_tabs", "max_providers", "max_plans",
    "monthly_fee", "plan_customers", "sms_free_per_month", "sms_rate", "sms_credits", "app_language",
    "online_pay_enabled", "cashfree_merchant_id", "public_page_enabled", "legal_name",
    "whatsapp_summary_enabled", "sms_enabled", "whatsapp_customers_enabled", "awaiting_first_payment",
]
COMPUTED = [
    "industry_type", "subscription_state", "days_left", "providers_used", "plans_used", "internet_sms_available",
    "sms_name_suggestions", "sms_name",
]


def add_months(d, months):
    month = d.month - 1 + months
    year = d.year + month // 12
    month = month % 12 + 1
    return date(year, month, min(d.day, calendar.monthrange(year, month)[1]))


class DistributorSerializer(serializers.ModelSerializer):
    class Meta:
        model = Distributor
        fields = ["id", "name", "mobile", "is_active", "created_at"]


class OrgComputedMixin(serializers.Serializer):
    # LCO Desk v1 serves cable TV / broadband operators only; the React app uses this to pick its layout.
    industry_type = serializers.SerializerMethodField()
    subscription_state = serializers.SerializerMethodField()
    days_left = serializers.SerializerMethodField()
    providers_used = serializers.SerializerMethodField()
    plans_used = serializers.SerializerMethodField()
    # Internet customers' SMS switched off platform-wide for now: the settings page hides those options.
    internet_sms_available = serializers.SerializerMethodField()
    # Short names (max 12 characters) for the end of customer SMS, made from the business name.
    sms_name_suggestions = serializers.SerializerMethodField()
    sms_name = serializers.SerializerMethodField()

    def get_sms_name_suggestions(self, obj):
        return smsname.suggestions(obj.name)

    def get_sms_name(self, obj):
        return obj.display_name

    def validate_sms_display_name(self, value):
        value = smsname.clean(value)
        if value and not smsname.is_valid(value):
            if len(value) > smsname.MAX_SMS_NAME:
                raise serializers.ValidationError("Use at most 12 characters.")
            raise serializers.ValidationError("Use letters, numbers, spaces and & . - only.")
        return value

    def get_internet_sms_available(self, obj):
        return settings.SMS_INTERNET_ENABLED

    def to_internal_value(self, data):
        # Accept lowercase / spaced input from phones before the format checks run.
        if hasattr(data, "get") and isinstance(data.get("gstin"), str):
            data = data.copy() if hasattr(data, "copy") else dict(data)
            data["gstin"] = data["gstin"].strip().upper()
        if hasattr(data, "get") and isinstance(data.get("upi_id"), str):
            data = data.copy() if hasattr(data, "copy") else dict(data)
            data["upi_id"] = data["upi_id"].strip()
        return super().to_internal_value(data)

    def get_industry_type(self, obj):
        return "isp-cable"

    def get_subscription_state(self, obj):
        return obj.subscription_state()

    def get_days_left(self, obj):
        return obj.days_left()

    def get_providers_used(self, obj):
        from customers.models import Provider

        return Provider.objects.filter(organization=obj).count()

    def get_plans_used(self, obj):
        from customers.models import Plan

        return Plan.objects.filter(organization=obj).count()


class OrganizationSerializer(OrgComputedMixin, serializers.ModelSerializer):
    """Platform admin (app owner): full control, can create the owner login and renew."""

    owner_name = serializers.CharField(write_only=True, required=False, allow_blank=True)
    owner_username = serializers.CharField(write_only=True, required=False)
    owner_password = serializers.CharField(write_only=True, required=False, min_length=8)
    renew_months = serializers.IntegerField(write_only=True, required=False, min_value=1, max_value=36)
    # The owner's login name, so the app owner knows which account a password reset applies to.
    owner_login = serializers.SerializerMethodField()
    sms_free_used = serializers.SerializerMethodField()
    sms_free_limit = serializers.SerializerMethodField()

    class Meta:
        model = Organization
        fields = [
            "id", "name", "code", *PLATFORM_CONTROLLED, *OWNER_EDITABLE, *COMPUTED, "created_at",
            "owner_name", "owner_username", "owner_password", "renew_months", "owner_login", "sms_free_used",
            "sms_free_limit",
        ]

    def get_sms_free_limit(self, obj):
        """Free SMS this month after the plan by customer count (may be more than sms_free_per_month)."""
        from .pricing import effective_free_sms

        return effective_free_sms(obj)

    def get_sms_free_used(self, obj):
        from .billing import free_used_this_month

        return free_used_this_month(obj.id)

    def get_owner_login(self, obj):
        from accounts.models import User

        # Only the app owner / distributor need it (password reset screen). Operator staff never see it.
        request = self.context.get("request")
        if not request or getattr(request.user, "role", None) not in (Roles.PLATFORM_ADMIN, Roles.DISTRIBUTOR):
            return None

        return User.objects.filter(organization=obj, role=Roles.OWNER).order_by("id").values_list(
            "username", flat=True).first()

    def validate_sms_rate(self, value):
        if value < 0 or value > 10:
            raise serializers.ValidationError("SMS rate must be between Rs.0 and Rs.10.")
        return value

    def validate_monthly_fee(self, value):
        if value is not None and value < 0:
            raise serializers.ValidationError("Monthly fee cannot be negative.")
        return value

    def validate(self, attrs):
        start = attrs.get("subscription_start", getattr(self.instance, "subscription_start", None))
        end = attrs.get("subscription_end", getattr(self.instance, "subscription_end", None))
        if start and end and end < start:
            raise serializers.ValidationError({"subscription_end": "End date must be after the start date."})
        if self.instance is None and attrs.get("owner_username"):
            from accounts.models import User

            if User.objects.filter(username__iexact=attrs["owner_username"]).exists():
                raise serializers.ValidationError({"owner_username": "This username is already taken."})
            if not attrs.get("owner_password"):
                raise serializers.ValidationError({"owner_password": "Set a password for the owner login."})
            validate_password(attrs["owner_password"])
        return attrs

    @transaction.atomic
    def create(self, validated_data):
        from accounts.models import User

        owner_name = validated_data.pop("owner_name", "")
        owner_username = validated_data.pop("owner_username", None)
        owner_password = validated_data.pop("owner_password", None)
        validated_data.pop("renew_months", None)
        # The mobile the app owner types is the operator's phone too (Business Profile > Phone).
        if validated_data.get("owner_mobile") and not validated_data.get("contact_phone"):
            validated_data["contact_phone"] = validated_data["owner_mobile"]
        org = super().create(validated_data)
        if owner_username:
            user = User(username=owner_username, name=owner_name, role=Roles.OWNER, organization=org,
                        mobile=org.owner_mobile, language=org.app_language)
            user.set_password(owner_password)
            user.save()
        return org

    def update(self, instance, validated_data):
        for key in ("owner_name", "owner_username", "owner_password"):
            validated_data.pop(key, None)
        if validated_data.get("owner_mobile") and not (validated_data.get("contact_phone") or instance.contact_phone):
            validated_data["contact_phone"] = validated_data["owner_mobile"]
        months = validated_data.pop("renew_months", None)
        if months:
            # Renew from the current end date, or from today if it has already ended.
            today = timezone.localdate()
            base = instance.subscription_end if instance.subscription_end and instance.subscription_end >= today \
                else today
            validated_data["subscription_end"] = add_months(base, months)
            if not instance.subscription_start:
                validated_data["subscription_start"] = today
            validated_data["awaiting_first_payment"] = False  # renewed by the app owner: switched on
            fee = validated_data.get("monthly_fee", instance.monthly_fee)
            if fee is None and validated_data.get("plan_customers", instance.plan_customers) == instance.plan_customers:
                # renewed by the app owner (plan not changed by hand): the plan for today's customers
                # sets the SMS included
                from .pricing import counted_customers, plan_for

                validated_data["plan_customers"] = plan_for(counted_customers(instance))["covers"]
        return super().update(instance, validated_data)


class DistributorOrganizationSerializer(OrgComputedMixin, serializers.ModelSerializer):
    """Distributors can add and view their operators. They never change one afterwards (see perform_update)."""

    class Meta:
        model = Organization
        fields = ["id", "name", "code", *PLATFORM_CONTROLLED, *OWNER_EDITABLE, *COMPUTED, "created_at"]
        read_only_fields = PLATFORM_CONTROLLED


class OrganizationOwnerSerializer(OrgComputedMixin, serializers.ModelSerializer):
    """Owners can change their own settings, not their status, subscription, limits or modules."""

    class Meta:
        model = Organization
        fields = ["id", "name", "code", *PLATFORM_CONTROLLED, *OWNER_EDITABLE, *COMPUTED]
        read_only_fields = ["name", "code", *PLATFORM_CONTROLLED]


class OrganizationStatusSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=Organization.Status.choices)


class PublicSignupSerializer(serializers.ModelSerializer):
    """What the public sign-up form may send. `website` is a hidden trap field: people leave it empty, bots fill it."""

    website = serializers.CharField(required=False, allow_blank=True, write_only=True)

    class Meta:
        model = SignupRequest
        fields = ["name", "mobile", "email", "business_name", "city", "service", "customer_count", "message", "language", "website",
                  "kind", "website_type", "site_url", "needs", "budget", "timeline"]
        extra_kwargs = {"language": {"required": False}}

    needs = serializers.ListField(child=serializers.ChoiceField(choices=list(SignupRequest.NEEDS)), required=False,
                                  max_length=len(SignupRequest.NEEDS))

    def validate_site_url(self, value):
        value = value.strip()
        if value and (len(value) > 300 or any(c in value for c in "<>\"\' ")):
            raise serializers.ValidationError("Enter a website address like www.example.com.")
        return value

    def validate(self, attrs):
        attrs = super().validate(attrs)
        needs = attrs.pop("needs", None) or []
        if attrs.get("kind") == SignupRequest.Kind.WEBSITE:
            if not attrs.get("website_type"):
                raise serializers.ValidationError({"website_type": "Choose what you need."})
            attrs["needs"] = ",".join(dict.fromkeys(needs))  # keep order, no repeats
            attrs["service"] = SignupRequest.Service.CABLE  # unused for website requests
            attrs["customer_count"] = ""
        else:
            for f in ("website_type", "site_url", "budget", "timeline"):
                attrs.pop(f, None)
        return attrs

    def validate_name(self, value):
        value = value.strip()
        if len(value) < 2:
            raise serializers.ValidationError("Enter your name.")
        return value

    def validate_mobile(self, value):
        return normalize_mobile(value)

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

    def validate_language(self, value):
        return (value or "")[:5]


class SignupRequestSerializer(serializers.ModelSerializer):
    """App owner's view of a sign-up. Only status and notes can be changed."""

    needs_display = serializers.ListField(read_only=True)

    class Meta:
        model = SignupRequest
        fields = [
            "id", "name", "mobile", "email", "business_name", "city", "service", "customer_count", "message",
            "language", "status", "notes", "submit_count", "created_at", "updated_at",
            "kind", "website_type", "site_url", "needs", "needs_display", "budget", "timeline",
        ]
        read_only_fields = [f for f in fields if f not in ("status", "notes")]


class PlatformPaymentSerializer(serializers.ModelSerializer):
    organization_name = serializers.CharField(source="organization.name", read_only=True)
    organization_code = serializers.CharField(source="organization.code", read_only=True)
    created_by_name = serializers.SerializerMethodField()

    class Meta:
        model = PlatformPayment
        fields = [
            "id", "organization", "organization_name", "organization_code", "kind", "quantity", "rate", "amount",
            "upi_app", "utr", "status", "admin_note", "created_by_name", "created_at", "decided_at", "gateway",
            "gateway_order_id", "plan_customers",
        ]
        read_only_fields = fields

    def get_created_by_name(self, obj):
        return (obj.created_by.name or obj.created_by.username) if obj.created_by else ""


class PlatformPaymentClaimSerializer(serializers.Serializer):
    """What the operator sends after paying. The amount is always worked out on the server."""

    kind = serializers.ChoiceField(choices=PlatformPayment.Kind.choices)
    quantity = serializers.IntegerField(min_value=1, max_value=100000)
    # Renewal only: the plan picked on the pricing page (500 / 1500 / 3000 ...). Checked on the server.
    plan_customers = serializers.IntegerField(min_value=1, max_value=1000000, required=False, allow_null=True)
    upi_app = serializers.ChoiceField(choices=[(a, a) for a in ("gpay", "phonepe", "paytm", "bhim")], required=False,
                                      allow_blank=True)
    # Optional: helps the app owner find the payment in the bank app.
    utr = serializers.RegexField(r"^[A-Za-z0-9]{6,30}$", required=False, allow_blank=True, error_messages={
        "invalid": "The UPI reference / UTR number should be 6-30 letters or digits."})

    def validate(self, attrs):
        if attrs["kind"] == PlatformPayment.Kind.RENEWAL and attrs["quantity"] > 24:
            raise serializers.ValidationError({"quantity": "Renew for at most 24 months at a time."})
        attrs["utr"] = (attrs.get("utr") or "").upper()
        if attrs["utr"] and PlatformPayment.objects.filter(utr=attrs["utr"]).exclude(
                status=PlatformPayment.Status.REJECTED).exists():
            raise serializers.ValidationError({"utr": "This UTR number was already submitted."})
        return attrs

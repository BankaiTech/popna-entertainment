from decimal import Decimal

from rest_framework import serializers

from core.mixins import OrgScopedPKField
from customers.models import Customer

from .models import Bill, Payment


class BillSerializer(serializers.ModelSerializer):
    customer_name = serializers.CharField(source="customer.name", read_only=True)
    customer_mobile = serializers.CharField(source="customer.mobile", read_only=True)
    category = serializers.CharField(source="customer.plan.category", read_only=True)
    balance = serializers.DecimalField(max_digits=10, decimal_places=2, read_only=True)
    period = serializers.SerializerMethodField()

    class Meta:
        model = Bill
        fields = [
            "id", "customer", "customer_name", "customer_mobile", "category", "period", "amount_due",
            "amount_paid", "discount", "balance", "due_date", "status",
        ]

    def get_period(self, obj):
        return obj.period.strftime("%Y-%m")


class PaymentSerializer(serializers.ModelSerializer):
    customer_id = OrgScopedPKField(source="customer", queryset=Customer.objects.all())
    bill_id = OrgScopedPKField(source="bill", queryset=Bill.objects.all(), required=False, allow_null=True)
    accuracy = serializers.FloatField(source="location_accuracy_m", required=False, allow_null=True)
    customer_name = serializers.CharField(source="customer.name", read_only=True)
    # Empty for an online payment (the customer paid himself).
    collected_by_name = serializers.CharField(source="collected_by.display_name", read_only=True, default="")
    collected_by_username = serializers.CharField(source="collected_by.username", read_only=True, default="")
    period = serializers.SerializerMethodField()
    customer_stb = serializers.CharField(source="customer.stb_number", read_only=True)
    operator_name = serializers.CharField(source="organization.name", read_only=True)
    operator_phone = serializers.CharField(source="organization.contact_phone", read_only=True)
    # Shown on receipts only when the operator has one.
    operator_gstin = serializers.CharField(source="organization.gstin", read_only=True)
    # The pack paid: an OTT / IPTV add-on's own name, else the customer's plan.
    plan_name = serializers.SerializerMethodField()
    # Receipts tab: WhatsApp to the customer and print in their language.
    customer_mobile = serializers.CharField(source="customer.mobile", read_only=True)
    customer_lang = serializers.CharField(source="customer.sms_language", read_only=True, default="")
    client_ref = serializers.RegexField(r"^[A-Za-z0-9-]{8,40}$", required=False, allow_null=True)
    offline_collected_at = serializers.DateTimeField(required=False, allow_null=True)
    latitude = serializers.DecimalField(
        max_digits=9, decimal_places=6, required=False, allow_null=True, min_value=Decimal("-90"),
        max_value=Decimal("90"),
    )
    longitude = serializers.DecimalField(
        max_digits=9, decimal_places=6, required=False, allow_null=True, min_value=Decimal("-180"),
        max_value=Decimal("180"),
    )

    def get_plan_name(self, obj):
        bill = obj.bill if obj.bill_id else None
        if bill is not None and bill.addon_id:
            return bill.addon.plan.name
        plan = obj.customer.plan if obj.customer_id else None
        return plan.name if plan else ""

    class Meta:
        model = Payment
        fields = [
            "id", "receipt_no", "customer_id", "customer_name", "bill_id", "period", "amount", "discount", "method",
            "collected_by", "collected_by_name", "collected_by_username", "collected_at", "latitude",
            "longitude", "accuracy", "note", "status", "cancel_reason", "cancelled_at",
            "client_ref", "offline_collected_at", "balance_after", "verify_code", "customer_stb", "plan_name",
            "group_ref",
            "customer_mobile", "customer_lang",
            "operator_name", "operator_phone", "operator_gstin", "office_check", "office_checked_at",
        ]
        read_only_fields = [
            "receipt_no", "collected_by", "collected_at", "status", "cancel_reason", "cancelled_at",
            "balance_after", "verify_code", "office_check", "office_checked_at", "group_ref",
        ]

    def to_internal_value(self, data):
        # GPS often returns 10+ decimals; store 6 (about 10 cm).
        data = data.copy() if hasattr(data, "copy") else dict(data)
        for key in ("latitude", "longitude"):
            if data.get(key) not in (None, ""):
                try:
                    data[key] = str(round(float(data[key]), 6))
                except (TypeError, ValueError):
                    pass
        return super().to_internal_value(data)

    def get_period(self, obj):
        return obj.bill.period.strftime("%Y-%m")


class CancelPaymentSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=200)

from decimal import ROUND_HALF_UP, Decimal

from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from core.models import OrgOwnedModel
from core.validators import normalize_mobile, validate_indian_mobile

TWO_PLACES = Decimal("0.01")



# Languages the broadband WhatsApp templates are registered in at Meta (docs/NOTIFICATIONS.md).
WHATSAPP_LANGUAGES = [("ta", "Tamil"), ("en", "English"), ("hi", "Hindi"), ("te", "Telugu"), ("kn", "Kannada"),
                      ("ml", "Malayalam")]

class ServiceCategory(models.TextChoices):
    CABLE = "cable", "Cable TV"
    INTERNET = "internet", "Internet"


class Provider(OrgOwnedModel):
    """A service the operator sells (GTPL cable, RailWire, BSNL...). The React app calls these 'products'."""

    name = models.CharField(max_length=50)
    category = models.CharField(max_length=20, choices=ServiceCategory.choices)
    is_active = models.BooleanField(default=True)
    description = models.TextField(blank=True)
    cutoff_day = models.PositiveSmallIntegerField(
        null=True, blank=True, validators=[MinValueValidator(1), MaxValueValidator(28)],
        help_text="Cable: bill due day of month for this provider's customers",
    )
    cutoff_days = models.PositiveSmallIntegerField(
        null=True, blank=True, validators=[MaxValueValidator(90)],
        help_text="Internet: days of service per recharge (for information)",
    )

    class Meta:
        ordering = ["category", "name"]
        constraints = [models.UniqueConstraint(fields=["organization", "name"], name="uniq_provider_per_org")]

    def __str__(self):
        return f"{self.name} ({self.category})"


class Area(OrgOwnedModel):
    name = models.CharField(max_length=100)

    class Meta:
        ordering = ["name"]
        constraints = [models.UniqueConstraint(fields=["organization", "name"], name="uniq_area_per_org")]

    def __str__(self):
        return self.name


class Plan(OrgOwnedModel):
    provider = models.CharField(max_length=50, help_text="GTPL, RailWire, BSNL, Krishiinet...")
    name = models.CharField(max_length=100)
    category = models.CharField(max_length=20, choices=ServiceCategory.choices)
    price = models.DecimalField(max_digits=10, decimal_places=2, help_text="Monthly price before GST")
    gst_rate = models.DecimalField(
        max_digits=5, decimal_places=2, default=0, validators=[MinValueValidator(0), MaxValueValidator(28)]
    )
    # What the customer pays per month: price + GST, worked out on every save (0% GST = same as price).
    # This is the amount shown everywhere and billed every month.
    price_with_gst = models.DecimalField(max_digits=10, decimal_places=2, default=0, editable=False)
    installation_amount = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    # Internet packs: how long one payment lasts (30 / 90 / 180 / 365...). Empty = the provider's length (30).
    validity_days = models.PositiveSmallIntegerField(null=True, blank=True)
    # OTT / IPTV pack sold on top of a customer's main internet plan; each has its own expiry (CustomerAddon).
    is_addon = models.BooleanField(default=False)
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["provider", "name"]
        constraints = [
            models.UniqueConstraint(fields=["organization", "provider", "name"], name="uniq_plan_per_org")
        ]

    def __str__(self):
        return f"{self.provider} - {self.name}"

    @staticmethod
    def with_gst(price, gst_rate):
        price, gst_rate = Decimal(price or 0), Decimal(gst_rate or 0)
        return (price * (Decimal(100) + gst_rate) / Decimal(100)).quantize(TWO_PLACES, ROUND_HALF_UP)

    def save(self, *args, **kwargs):
        self.price_with_gst = self.with_gst(self.price, self.gst_rate)
        fields = kwargs.get("update_fields")
        if fields is not None and ("price" in fields or "gst_rate" in fields):
            kwargs["update_fields"] = set(fields) | {"price_with_gst"}
        super().save(*args, **kwargs)

    @property
    def final_price(self):
        """Monthly amount incl. GST (stored as price_with_gst)."""
        return self.with_gst(self.price, self.gst_rate) if self.pk is None else self.price_with_gst


class Customer(OrgOwnedModel):
    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        INACTIVE = "inactive", "Inactive"

    customer_code = models.CharField(max_length=30, blank=True, help_text="Operator's own ID / CAN / CAF")
    name = models.CharField(max_length=150)
    # Optional: many cable customers have no mobile on record. No mobile = no SMS.
    mobile = models.CharField(max_length=15, blank=True, validators=[validate_indian_mobile])
    email = models.EmailField(blank=True)
    plan = models.ForeignKey(Plan, on_delete=models.PROTECT, related_name="customers")
    area = models.ForeignKey(Area, null=True, blank=True, on_delete=models.SET_NULL, related_name="customers")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.ACTIVE)
    due_day = models.PositiveSmallIntegerField(
        null=True, blank=True, validators=[MinValueValidator(1), MaxValueValidator(28)],
        help_text="Day of month the bill is due. Empty = operator default.",
    )
    permanent_discount = models.DecimalField(
        max_digits=5, decimal_places=2, default=0, validators=[MinValueValidator(0), MaxValueValidator(100)]
    )
    sms_opt_in = models.BooleanField(default=True, help_text="Internet only. Cable SMS are always sent.")
    # Blank = use the operator's default SMS language.
    sms_language = models.CharField(max_length=2, blank=True, choices=[("en", "English"), ("ta", "Tamil")])
    # WhatsApp messages only (broadband): chosen by the owner / manager. Empty = SMS language, else the operator's.
    whatsapp_language = models.CharField(max_length=2, blank=True, choices=WHATSAPP_LANGUAGES)
    valid_until = models.DateField(
        null=True, blank=True,
        help_text="Internet: plan expiry date (rolling validity). Cable uses the monthly cut-off day instead.",
    )
    box_number = models.CharField(max_length=50, blank=True)
    stb_number = models.CharField(max_length=50, blank=True)
    can_caf_id = models.CharField(max_length=50, blank=True)
    address_line1 = models.CharField(max_length=200, blank=True)
    address_line2 = models.CharField(max_length=200, blank=True)
    city = models.CharField(max_length=100, blank=True)
    state = models.CharField(max_length=100, blank=True, default="Tamil Nadu")
    pincode = models.CharField(max_length=10, blank=True)
    notes = models.TextField(blank=True)
    # Field staff who collect from this customer. Empty = every agent / technician sees the customer.
    # Personal pay link lcodesk.in/p/<pay_code> (WhatsApp reminders) for customers without a QR sticker.
    pay_code = models.CharField(max_length=16, null=True, blank=True, unique=True)
    collectors = models.ManyToManyField("accounts.User", blank=True, related_name="assigned_customers")

    class Meta:
        ordering = ["name"]
        indexes = [
            models.Index(fields=["organization", "status"]),
            models.Index(fields=["organization", "mobile"]),
        ]

    def __str__(self):
        return f"{self.name} ({self.mobile})"

    def save(self, *args, **kwargs):
        self.mobile = normalize_mobile(self.mobile)
        super().save(*args, **kwargs)

    @property
    def category(self):
        return self.plan.category

    @property
    def is_cable(self):
        return self.plan.category == ServiceCategory.CABLE

    def effective_due_day(self):
        """Customer's own due day → provider's due day (cable) → operator default."""
        if self.due_day:
            return self.due_day
        provider = Provider.objects.filter(
            organization_id=self.organization_id, name__iexact=self.plan.provider
        ).only("cutoff_day").first()
        if provider and provider.cutoff_day:
            return provider.cutoff_day
        return self.organization.default_due_day

    def validity_days(self):
        """Internet plan length in days: the plan's own pack length, else the provider's, default 30."""
        if self.plan.validity_days:
            return self.plan.validity_days
        provider = Provider.objects.filter(
            organization_id=self.organization_id, name__iexact=self.plan.provider
        ).only("cutoff_days").first()
        return (provider.cutoff_days if provider and provider.cutoff_days else 30)

    def service_status(self, current_bill=None, today=None):
        """
        Cable:    active | due (unpaid, before cut-off) | cut_off (unpaid after the cut-off date)
        Internet: active | expiring (within reminder days) | expired | not_started
        LCO Desk cannot switch the signal off itself; 'cut_off'/'expired' tell the operator to act
        in the provider's portal (GTPL / RailWire / BSNL).
        """
        from django.utils import timezone

        today = today or timezone.localdate()
        if self.is_cable:
            if current_bill is None or current_bill.status in ("paid", "cancelled"):
                return "active"
            return "cut_off" if today > current_bill.due_date else "due"
        if self.valid_until is None:
            return "not_started"
        if today > self.valid_until:
            return "expired"
        if (self.valid_until - today).days <= self.organization.reminder_days_before:
            return "expiring"
        return "active"

    def monthly_amount(self):
        amount = self.plan.final_price * (Decimal(100) - self.permanent_discount) / Decimal(100)
        return amount.quantize(TWO_PLACES, ROUND_HALF_UP)


def visible_customer_ids(user, organization):
    """
    Customers this user may see. Owner / manager: all. Agent / technician: customers assigned to them,
    plus customers with nobody assigned (those are shared by all field staff).
    Returns None when there is no restriction.
    """
    from core.permissions import Roles

    if user.role not in Roles.FIELD:
        return None
    return (
        Customer.objects.filter(organization=organization)
        .filter(models.Q(collectors=user) | models.Q(collectors__isnull=True))
        .values("id")
    )



class CustomerAddon(OrgOwnedModel):
    """An OTT / IPTV pack on top of a broadband customer's main plan (Plan.is_addon). Each pack has its own
    expiry and its own renewal bills (Bill.addon); paying extends it from its old expiry, like the main plan."""

    customer = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name="addons")
    plan = models.ForeignKey(Plan, on_delete=models.PROTECT, related_name="addon_subscriptions")
    valid_until = models.DateField(null=True, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["valid_until", "id"]
        constraints = [models.UniqueConstraint(fields=["customer", "plan"], condition=models.Q(is_active=True),
                                               name="uniq_active_addon_per_customer")]

    def __str__(self):
        return f"{self.customer} + {self.plan}"

    def validity_days(self):
        return self.plan.validity_days or 30

    def price(self):
        return self.plan.final_price

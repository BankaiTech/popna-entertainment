from datetime import date
from decimal import Decimal

from django.core.validators import MaxValueValidator, MinValueValidator, RegexValidator
from django.db import models
from django.utils import timezone

from core.models import TimeStampedModel
from core.validators import APP_LANGUAGES, normalize_mobile, validate_indian_mobile

# Module keys understood by the React app (ALL_MODULES in src/models/types.ts).
# Only modules the LCO Desk server fully supports. New connections and reports come later.
DEFAULT_MODULES = [
    "dashboard", "contacts", "collect", "duty", "live-map", "cutoff", "invoices", "purchase-invoices",
    "inventory-products", "products", "users", "settings", "sms-log", "complaints",
]
DEFAULT_SETTINGS_TABS = ["company", "products", "billing", "sms-templates"]

gstin_validator = RegexValidator(
    r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$", "Enter a valid 15-character GSTIN, e.g. 33ABCDE1234F1Z5."
)
upi_validator = RegexValidator(r"^[A-Za-z0-9.\-_]{2,256}@[A-Za-z]{2,64}$", "Enter a valid UPI ID, e.g. name@okaxis.")


def default_modules():
    return list(DEFAULT_MODULES)


def default_settings_tabs():
    return list(DEFAULT_SETTINGS_TABS)


class Distributor(TimeStampedModel):
    """Optional level above operators (e.g. one person managing several LCOs)."""

    name = models.CharField(max_length=150)
    mobile = models.CharField(max_length=15, blank=True, validators=[validate_indian_mobile])
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class Organization(TimeStampedModel):
    """One cable / broadband operator (a tenant)."""

    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        DISABLED = "disabled", "Disabled (waiting for platform approval)"
        SUSPENDED = "suspended", "Suspended"

    class OwnerAlertMode(models.TextChoices):
        PER_PAYMENT = "per_payment", "SMS for every payment"
        DAILY_SUMMARY = "daily_summary", "One SMS summary per day"

    distributor = models.ForeignKey(
        Distributor, null=True, blank=True, on_delete=models.PROTECT, related_name="organizations"
    )
    name = models.CharField(max_length=150)
    code = models.SlugField(max_length=20, unique=True, help_text="Short code used in receipt numbers, e.g. CGP01")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.ACTIVE)
    # Set only by the platform admin (app owner). The end date itself is still usable;
    # the subscription stops at midnight IST after it. Empty end date = no expiry.
    subscription_start = models.DateField(null=True, blank=True)
    subscription_end = models.DateField(null=True, blank=True)
    # Signed up on lcodesk.in by themselves (orgs/self_signup.py): locked until the first plan payment, which
    # clears this. Still set after 7 days = never paid: the account is deleted (run_scheduler).
    awaiting_first_payment = models.BooleanField(default=False, db_index=True)
    allowed_modules = models.JSONField(default=default_modules, blank=True)
    allowed_settings_tabs = models.JSONField(default=default_settings_tabs, blank=True)
    # Plan limits set by the platform admin. Empty = unlimited.
    max_providers = models.PositiveIntegerField(null=True, blank=True, help_text="Empty = unlimited")
    max_plans = models.PositiveIntegerField(null=True, blank=True, help_text="Empty = unlimited")

    owner_mobile = models.CharField(max_length=15, blank=True, validators=[validate_indian_mobile])
    extra_alert_mobiles = models.CharField(
        max_length=200, blank=True, help_text="Comma-separated mobiles that also get owner alerts"
    )
    sms_display_name = models.CharField(max_length=12, blank=True,
                                        help_text="Name at the end of every customer SMS, max 12 characters")
    # App language for this operator's staff (each user can still have their own). Empty = English.
    app_language = models.CharField(max_length=5, blank=True, choices=APP_LANGUAGES)
    sms_language = models.CharField(max_length=2, default="en", choices=[("en", "English"), ("ta", "Tamil")],
                                    help_text="Default SMS language for customers")

    # Business profile (shown on receipts / invoices)
    business_address = models.TextField(blank=True)
    gstin = models.CharField(max_length=15, blank=True, validators=[gstin_validator])
    contact_phone = models.CharField(max_length=15, blank=True, validators=[validate_indian_mobile])
    contact_email = models.EmailField(blank=True)
    upi_id = models.CharField(max_length=100, blank=True, validators=[upi_validator])
    upi_payee_name = models.CharField(max_length=60, blank=True)

    # Billing & reminders
    default_due_day = models.PositiveSmallIntegerField(
        default=10, validators=[MinValueValidator(1), MaxValueValidator(28)]
    )
    reminder_days_before = models.PositiveSmallIntegerField(
        default=3, validators=[MinValueValidator(0), MaxValueValidator(15)]
    )
    second_reminder_days_before = models.PositiveSmallIntegerField(
        null=True, blank=True, validators=[MinValueValidator(0), MaxValueValidator(15)],
        help_text="Optional second reminder, e.g. 1 day before or 0 = on the due date",
    )
    # Cable reminders and cable payment SMS are ALWAYS on (operator requirement). Internet is optional.
    internet_reminders_enabled = models.BooleanField(default=False)
    internet_payment_sms_enabled = models.BooleanField(default=False)
    owner_alert_mode = models.CharField(
        max_length=20, choices=OwnerAlertMode.choices, default=OwnerAlertMode.PER_PAYMENT
    )

    # Field staff rules
    # Platform billing, set per operator by the app owner (superadmin).
    monthly_fee = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True,
                                      help_text="Special LCO Desk fee per month (Rs). Empty = price by customer count")
    # Customers covered by the plan last paid on customer-count prices (500 / 1,500 / 3,000, or the exact count
    # above that). Sets the SMS included each month. Empty = not paid on these prices yet (own free SMS only).
    plan_customers = models.PositiveIntegerField(null=True, blank=True,
                                                 help_text="Customers covered by the plan last paid. Empty = not "
                                                           "on customer-count prices yet")
    sms_free_per_month = models.PositiveIntegerField(default=70, help_text="Free SMS every month (at least; "
                                                     "the plan by customer count may include more)")
    sms_rate = models.DecimalField(max_digits=6, decimal_places=2, default=Decimal("0.35"),
                                   help_text="Rs per SMS after the free ones")
    sms_credits = models.PositiveIntegerField(default=0, help_text="Paid SMS left (bought, not yet used)")
    # Superadmin's switch: off = no SMS at all for this operator (not sent, not charged), e.g. unpaid or misuse.
    sms_enabled = models.BooleanField(default=True)
    # WhatsApp to broadband customers (renewal reminder with pay link, receipt link; Meta templates; each message
    # uses one SMS credit). The superadmin ALLOWS it (whatsapp_customers_enabled); the operator then switches it on
    # (customer_whatsapp_enabled) and picks how many days before a plan / pack ends the reminder goes.
    whatsapp_customers_enabled = models.BooleanField(default=False)
    customer_whatsapp_enabled = models.BooleanField(default=False)
    # Language of customers' WhatsApp messages, for every customer without their own (Customers -> Edit).
    # Blank = their SMS language, else the operator's app language.
    customer_whatsapp_language = models.CharField(
        max_length=2, blank=True,
        choices=[("ta", "Tamil"), ("en", "English"), ("hi", "Hindi"), ("te", "Telugu"), ("kn", "Kannada"), ("ml", "Malayalam")])
    whatsapp_reminder_days = models.PositiveSmallIntegerField(
        default=3, validators=[MinValueValidator(1), MaxValueValidator(4)])

    def customer_whatsapp_on(self):
        return bool(self.whatsapp_customers_enabled and self.customer_whatsapp_enabled)

    tracking_enabled = models.BooleanField(default=True)
    require_gps_for_collection = models.BooleanField(default=True)
    require_checkin_for_collection = models.BooleanField(default=True)

    # Customers pay this operator online (QR sticker on the box) through LCO Desk's Cashfree partner account.
    # Cashfree settles the money to the operator's own bank. Set by the platform admin after the operator's
    # Cashfree KYC is done (billing/online.py).
    online_pay_enabled = models.BooleanField(default=False)
    cashfree_merchant_id = models.CharField(max_length=64, blank=True,
                                            help_text="Cashfree partner dashboard > Merchants: this operator's merchant ID")
    # Public business page lcodesk.in/o/<code> (orgs/public_page.py): payment gateways' KYC checks that the
    # merchant's website shows its legal name, contact details and policies. Off until the platform admin turns it on.
    public_page_enabled = models.BooleanField(default=False)
    legal_name = models.CharField(max_length=150, blank=True, help_text="Owner / legal name as on PAN or GST")
    # 8 PM day summary to the owner's mobile on WhatsApp (Meta charges per message, so the superadmin decides).
    whatsapp_summary_enabled = models.BooleanField(default=False)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return f"{self.name} ({self.code})"

    def save(self, *args, **kwargs):
        self.owner_mobile = normalize_mobile(self.owner_mobile)
        self.contact_phone = normalize_mobile(self.contact_phone)
        self.gstin = (self.gstin or "").upper()
        self.code = (self.code or "").upper()
        super().save(*args, **kwargs)
        if self.pk:  # free SMS limit may change with fee / plan
            from django.core.cache import cache
            cache.delete(f"sms_free_limit:{self.pk}")

    def subscription_state(self, today=None):
        """'active' | 'expired' | 'not_started'. Uses the Indian date, not the server's UTC date."""
        today = today or timezone.localdate()
        if self.subscription_start and today < self.subscription_start:
            return "not_started"
        if self.subscription_end and today > self.subscription_end:
            return "expired"
        return "active"

    def days_left(self, today=None):
        if not self.subscription_end:
            return None
        today = today or timezone.localdate()
        return (self.subscription_end - today).days

    @property
    def display_name(self):
        """Name signed at the end of customer SMS (max 12 characters)."""
        from .smsname import sms_name

        return sms_name(self)

    def alert_mobiles(self):
        numbers = [self.owner_mobile] + [normalize_mobile(m) for m in self.extra_alert_mobiles.split(",")]
        seen, result = set(), []
        for n in numbers:
            if n and n not in seen:
                seen.add(n)
                result.append(n)
        return result


class SignupRequest(TimeStampedModel):
    """Someone who filled a public form. The app owner calls them back.
    kind=lco_desk: wants LCO Desk (the owner creates the operator by hand).
    kind=website:  wants a website revamp / new website / app built for them (the owner sends a quote)."""

    class Kind(models.TextChoices):
        LCO_DESK = "lco_desk", "LCO Desk sign-up"
        WEBSITE = "website", "Website / app request"

    class WebsiteType(models.TextChoices):
        REVAMP = "revamp", "Revamp existing website"
        NEW = "new", "New website"
        APP = "app", "Mobile app"

    # What a website request may ask for (stored comma separated in `needs`).
    NEEDS = {"design": "New look and design", "mobile": "Faster and mobile-friendly", "payments": "Online payments",
             "app": "Mobile app", "pages": "More pages", "seo": "Show up on Google", "language": "In my language"}

    class Budget(models.TextChoices):
        UNDER_15K = "under_15k", "Under Rs 15,000"
        K15_30 = "15k_30k", "Rs 15,000 - 30,000"
        K30_75 = "30k_75k", "Rs 30,000 - 75,000"
        OVER_75K = "over_75k", "Above Rs 75,000"
        NOT_SURE = "not_sure", "Not sure yet"

    class Timeline(models.TextChoices):
        ASAP = "asap", "As soon as possible"
        MONTH = "month", "Within a month"
        QUARTER = "quarter", "In 1-3 months"
        EXPLORING = "exploring", "Just exploring"

    class Service(models.TextChoices):
        CABLE = "cable", "Cable TV"
        INTERNET = "internet", "Internet"
        BOTH = "both", "Cable TV + Internet"

    class Size(models.TextChoices):
        UNDER_500 = "under_500", "Under 500"
        UP_TO_2000 = "500_2000", "500 - 2,000"
        UP_TO_5000 = "2000_5000", "2,000 - 5,000"
        OVER_5000 = "over_5000", "Over 5,000"

    class Status(models.TextChoices):
        NEW = "new", "New"
        CONTACTED = "contacted", "Contacted"
        JOINED = "joined", "Joined"
        NOT_INTERESTED = "not_interested", "Not interested"

    name = models.CharField(max_length=100)
    mobile = models.CharField(max_length=15, validators=[validate_indian_mobile])
    email = models.EmailField(blank=True)
    business_name = models.CharField(max_length=150)
    city = models.CharField(max_length=100)
    service = models.CharField(max_length=10, choices=Service.choices, default=Service.CABLE)
    customer_count = models.CharField(max_length=10, choices=Size.choices, blank=True)
    message = models.TextField(blank=True, max_length=1000)
    language = models.CharField(max_length=5, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.NEW, db_index=True)
    notes = models.TextField(blank=True, max_length=2000)  # app owner's call notes
    submit_count = models.PositiveIntegerField(default=1)  # same mobile sent the form again
    kind = models.CharField(max_length=10, choices=Kind.choices, default=Kind.LCO_DESK, db_index=True)
    website_type = models.CharField(max_length=10, choices=WebsiteType.choices, blank=True)
    site_url = models.CharField(max_length=300, blank=True)  # their current website, as typed
    needs = models.CharField(max_length=200, blank=True)     # comma separated keys of NEEDS
    budget = models.CharField(max_length=12, choices=Budget.choices, blank=True)
    timeline = models.CharField(max_length=12, choices=Timeline.choices, blank=True)

    def needs_display(self):
        return [self.NEEDS.get(k, k) for k in self.needs.split(",") if k]

    class Meta:
        ordering = ["-created_at"]

    def save(self, *args, **kwargs):
        self.mobile = normalize_mobile(self.mobile)
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.business_name} ({self.mobile})"


class PlatformPayment(TimeStampedModel):
    """
    An operator says "I paid LCO Desk by UPI" (SMS pack or subscription renewal), optionally with the UTR.
    UPI to a personal ID has no automatic confirmation, so the app owner checks the bank app and approves.
    Approving adds the SMS credits or extends the subscription.
    """

    class Kind(models.TextChoices):
        SMS = "sms", "SMS pack"
        RENEWAL = "renewal", "Subscription renewal"

    class Status(models.TextChoices):
        CREATED = "created", "Online payment started"   # Cashfree order made, not paid yet
        PENDING = "pending", "Waiting for check"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"

    class Gateway(models.TextChoices):
        UPI_QR = "upi_qr", "UPI QR (manual check)"
        CASHFREE = "cashfree", "Cashfree (automatic)"
        PAYU = "payu", "PayU (automatic)"

    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="platform_payments")
    kind = models.CharField(max_length=10, choices=Kind.choices)
    quantity = models.PositiveIntegerField(help_text="SMS count, or months for a renewal")
    rate = models.DecimalField(max_digits=10, decimal_places=2, help_text="Rs per SMS / per month at the time")
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    plan_customers = models.PositiveIntegerField(null=True, blank=True,
                                                 help_text="Renewal: customers covered by the plan priced at checkout")
    upi_app = models.CharField(max_length=10, blank=True)
    utr = models.CharField(max_length=30, blank=True, help_text="UPI reference / UTR number (optional)")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING, db_index=True)
    admin_note = models.CharField(max_length=300, blank=True)
    gateway = models.CharField(max_length=10, choices=Gateway.choices, default=Gateway.UPI_QR)
    gateway_order_id = models.CharField(max_length=45, blank=True, db_index=True)  # our order id at Cashfree / PayU
    created_by = models.ForeignKey("accounts.User", null=True, on_delete=models.SET_NULL, related_name="+")
    decided_by = models.ForeignKey("accounts.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    decided_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.organization.code} {self.kind} Rs.{self.amount} ({self.status})"


class AccountDeletionRequest(models.Model):
    """An owner asked us to delete their operator account (Google Play / App Store rule: account deletion
    must be possible from inside the app). The platform admin completes it in Superadmin → Sign-up requests;
    the owner can cancel while it is pending. Name / code are copied so the record survives the deletion."""

    class Status(models.TextChoices):
        PENDING = "pending", "Waiting"
        CANCELLED = "cancelled", "Cancelled by the owner"
        DONE = "done", "Deleted"

    organization = models.ForeignKey(Organization, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    org_code = models.CharField(max_length=20)
    org_name = models.CharField(max_length=200)
    requested_by = models.ForeignKey("accounts.User", null=True, blank=True, on_delete=models.SET_NULL,
                                     related_name="+")
    reason = models.CharField(max_length=500, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    created_at = models.DateTimeField(auto_now_add=True)
    closed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

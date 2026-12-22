from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.utils import timezone

from core.models import OrgOwnedModel


class Bill(OrgOwnedModel):
    class Status(models.TextChoices):
        UNPAID = "unpaid", "Unpaid"
        PARTIAL = "partial", "Partially paid"
        PAID = "paid", "Paid"
        CANCELLED = "cancelled", "Cancelled"

    customer = models.ForeignKey("customers.Customer", on_delete=models.PROTECT, related_name="bills")
    period = models.DateField(help_text="First day of the billing month")
    amount_due = models.DecimalField(max_digits=10, decimal_places=2)
    amount_paid = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    discount = models.DecimalField(max_digits=10, decimal_places=2, default=0, help_text="Instant discount given")
    due_date = models.DateField(help_text="Cable: monthly cut-off date. Internet: plan expiry date.")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.UNPAID)
    # Internet: the customer's expiry before this bill renewed it (restored if the payment is cancelled)
    previous_valid_until = models.DateField(null=True, blank=True, editable=False)
    # Internet: the end date this bill's payment renewed the plan / pack to (shown on the receipt).
    renewed_to = models.DateField(null=True, blank=True, editable=False)
    # Set for an add-on pack's renewal bill (OTT / IPTV); empty = the customer's main plan.
    addon = models.ForeignKey("customers.CustomerAddon", null=True, blank=True, on_delete=models.PROTECT,
                              related_name="bills")

    class Meta:
        ordering = ["-period", "customer__name"]
        constraints = [
            models.UniqueConstraint(fields=["customer", "period"], condition=models.Q(addon__isnull=True),
                                    name="uniq_bill_per_month"),
            models.UniqueConstraint(fields=["addon", "period"], condition=models.Q(addon__isnull=False),
                                    name="uniq_addon_bill_per_period"),
        ]
        indexes = [
            models.Index(fields=["organization", "period", "status"]),
            models.Index(fields=["organization", "due_date", "status"]),
        ]

    def __str__(self):
        return f"{self.customer} {self.period:%b %Y}"

    @property
    def balance(self):
        return max(self.amount_due - self.discount - self.amount_paid, 0)

    def refresh_status(self):
        if self.status == self.Status.CANCELLED:
            return
        if self.amount_paid <= 0 and self.discount < self.amount_due:
            self.status = self.Status.UNPAID
        elif self.amount_paid + self.discount < self.amount_due:
            self.status = self.Status.PARTIAL
        else:
            self.status = self.Status.PAID


class Payment(OrgOwnedModel):
    class Method(models.TextChoices):
        CASH = "cash", "Cash"
        UPI = "upi", "UPI"
        CARD = "card", "Card"
        OTHER = "other", "Other"
        ONLINE = "online", "Online (customer paid)"  # QR sticker / pay link through Cashfree

    class Status(models.TextChoices):
        VALID = "valid", "Valid"
        CANCELLED = "cancelled", "Cancelled"

    class OfficeCheck(models.TextChoices):
        # UPI / card / other entered by field staff: the office confirms the money reached the account.
        # "Not received" counts as cash the staff member still holds (see billing/cash.py).
        NONE = "none", "Not needed"
        PENDING = "pending", "To check"
        RECEIVED = "received", "Received"
        NOT_RECEIVED = "not_received", "Not received"

    bill = models.ForeignKey(Bill, on_delete=models.PROTECT, related_name="payments")
    customer = models.ForeignKey("customers.Customer", on_delete=models.PROTECT, related_name="payments")
    amount = models.DecimalField(max_digits=10, decimal_places=2, validators=[MinValueValidator(0)])
    discount = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    method = models.CharField(max_length=10, choices=Method.choices, default=Method.CASH)
    # Empty only for an online payment the customer made himself (method ONLINE): no staff member took it.
    collected_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="payments_collected", null=True, blank=True
    )
    # Server time — the client cannot back-date a collection.
    collected_at = models.DateTimeField(default=timezone.now)
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    location_accuracy_m = models.FloatField(null=True, blank=True)
    receipt_no = models.CharField(max_length=40)
    # Several packs paid together (one UPI payment / one collection): their receipts share this reference.
    group_ref = models.CharField(max_length=45, blank=True, db_index=True)
    note = models.CharField(max_length=200, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.VALID)
    cancelled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancel_reason = models.CharField(max_length=200, blank=True)
    # Made by the phone for each tap on "Collect": a retry or an offline sync with the same ref never saves twice.
    client_ref = models.CharField(max_length=40, null=True, blank=True)
    # Collected with no internet: when the agent actually took the money (phone clock, limited to the last
    # 3 days). collected_at stays the server time it reached us.
    offline_collected_at = models.DateTimeField(null=True, blank=True)
    # Balance left on the bill right after this payment (printed on the receipt, also on reprints).
    balance_after = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    # Short random code for the "scan to verify" QR on receipts. Not guessable; shows no mobile number.
    verify_code = models.CharField(max_length=12, null=True, blank=True, unique=True)
    office_check = models.CharField(max_length=14, choices=OfficeCheck.choices, default=OfficeCheck.NONE)
    office_checked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    office_checked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-collected_at"]
        constraints = [
            models.UniqueConstraint(fields=["organization", "receipt_no"], name="uniq_receipt_per_org"),
            models.UniqueConstraint(fields=["organization", "client_ref"], name="uniq_client_ref_per_org"),
        ]
        indexes = [
            models.Index(fields=["organization", "-collected_at"]),
            models.Index(fields=["organization", "collected_by", "-collected_at"]),
            models.Index(fields=["organization", "office_check"]),
        ]

    def __str__(self):
        return f"{self.receipt_no} Rs.{self.amount}"


class ReceiptCounter(models.Model):
    """
    Kept in its own table on purpose: saving operator settings can never
    overwrite the counter and cause duplicate receipt numbers.
    """

    organization = models.OneToOneField("orgs.Organization", on_delete=models.CASCADE, primary_key=True)
    last_number = models.PositiveIntegerField(default=0)


VERIFY_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # no 0/O, 1/I/L


def new_verify_code():
    import secrets

    return "".join(secrets.choice(VERIFY_ALPHABET) for _ in range(10))


class CashHandover(OrgOwnedModel):
    """Cash an agent gave to the owner / manager. Cash with an agent = valid cash collected - handed over.

    Never edited or deleted; a mistake is cancelled by the owner with a reason.
    """

    class Status(models.TextChoices):
        VALID = "valid", "Valid"
        CANCELLED = "cancelled", "Cancelled"

    agent = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="cash_handed_over")
    amount = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(0)])
    received_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="cash_received")
    note = models.CharField(max_length=200, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.VALID)
    cancelled_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT,
                                     related_name="+")
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancel_reason = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["organization", "agent", "-created_at"])]


STICKER_ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"  # no 0/o, 1/l/i: easy to type from the label


def new_sticker_code():
    import secrets

    return "".join(secrets.choice(STICKER_ALPHABET) for _ in range(10))


class PaySticker(models.Model):
    """
    A numbered QR sticker for the back of a set-top box. Printed blank in rolls (platform admin), then an
    agent links it to a customer on site. Scanning it opens lcodesk.in/p/<code>: the customer pays online.

    The QR holds a random code (not the number), so stickers can't be guessed by counting. Once linked, a
    sticker belongs to that operator for good; unlinking frees it for another customer of the same operator.
    """

    number = models.PositiveIntegerField(unique=True)
    code = models.CharField(max_length=16, unique=True, default=new_sticker_code)
    batch = models.CharField(max_length=40, blank=True)
    organization = models.ForeignKey("orgs.Organization", null=True, blank=True, on_delete=models.PROTECT,
                                     related_name="pay_stickers")
    customer = models.ForeignKey("customers.Customer", null=True, blank=True, on_delete=models.SET_NULL,
                                 related_name="pay_stickers")
    linked_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                  related_name="+")
    linked_at = models.DateTimeField(null=True, blank=True)
    is_void = models.BooleanField(default=False, help_text="Lost / damaged: the QR stops working")
    # Printed by the operator's owner / manager (belongs to that operator from the start); empty = made by
    # the platform admin as blank rolls.
    made_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["number"]
        constraints = [
            # One working sticker per customer.
            models.UniqueConstraint(fields=["customer"], condition=models.Q(customer__isnull=False, is_void=False),
                                    name="uniq_active_sticker_per_customer"),
        ]

    def __str__(self):
        return f"Sticker {self.number:05d}"


class OnlineOrder(OrgOwnedModel):
    """
    One attempt by a customer to pay online (Cashfree order under the operator's partner merchant ID).
    Becomes a Payment only after LCO Desk asks Cashfree and Cashfree says PAID for exactly this amount.
    If the bill was already paid in the meantime (cash the same day), the money is refunded automatically.
    """

    class Status(models.TextChoices):
        CREATED = "created", "Waiting for payment"
        PAID = "paid", "Paid"
        REFUND_PENDING = "refund_pending", "Paid twice - refund starting"
        REFUNDED = "refunded", "Paid twice - refunded"
        EXPIRED = "expired", "Not paid"

    order_id = models.CharField(max_length=45, unique=True)
    customer = models.ForeignKey("customers.Customer", on_delete=models.PROTECT, related_name="online_orders")
    bill = models.ForeignKey(Bill, on_delete=models.PROTECT, related_name="online_orders")
    sticker = models.ForeignKey(PaySticker, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    merchant_id = models.CharField(max_length=64)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.CREATED, db_index=True)
    # Several packs in one payment: bill is the first, extra_bills the rest (amount = all their balances).
    extra_bills = models.ManyToManyField(Bill, blank=True, related_name="+")
    payment = models.OneToOneField(Payment, null=True, blank=True, on_delete=models.PROTECT, related_name="online_order")
    paid_at = models.DateTimeField(null=True, blank=True)
    refund_id = models.CharField(max_length=45, blank=True)
    # Cashfree's refund state once asked (PENDING / SUCCESS / CANCELLED / ONHOLD): checked until SUCCESS.
    refund_status = models.CharField(max_length=20, blank=True)
    note = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["status", "created_at"])]

    def __str__(self):
        return f"{self.order_id} ({self.status})"

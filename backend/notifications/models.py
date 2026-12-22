from django.db import models
from django.utils import timezone

from core.models import OrgOwnedModel


class SmsMessage(OrgOwnedModel):
    """Outbox: every SMS is saved first, then sent by the scheduler (with retries)."""

    class Kind(models.TextChoices):
        PAYMENT_RECEIPT = "payment_receipt", "Payment receipt (customer)"
        OWNER_PAYMENT_ALERT = "owner_payment_alert", "Payment alert (owner)"
        DUE_REMINDER = "due_reminder", "Due reminder (customer)"
        OWNER_DAILY_SUMMARY = "owner_daily_summary", "Daily summary (owner)"

    class Language(models.TextChoices):
        ENGLISH = "en", "English"
        TAMIL = "ta", "Tamil"

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        SENDING = "sending", "Sending"
        SENT = "sent", "Sent"
        FAILED = "failed", "Failed"

    kind = models.CharField(max_length=30, choices=Kind.choices)
    to_mobile = models.CharField(max_length=15)
    customer = models.ForeignKey("customers.Customer", null=True, blank=True, on_delete=models.SET_NULL,
                                 related_name="sms_messages")
    recipient_name = models.CharField(max_length=150, blank=True)
    language = models.CharField(max_length=2, choices=Language.choices, default=Language.ENGLISH)
    template_id = models.CharField(max_length=40, blank=True)
    # "whatsapp": sent as a Meta WhatsApp template (template_id + params) instead of an SMS. Same outbox, same
    # billing: one WhatsApp message uses one SMS from the operator's free SMS or credits.
    channel = models.CharField(max_length=10, default="sms", choices=[("sms", "SMS"), ("whatsapp", "WhatsApp")])
    params = models.JSONField(default=list, blank=True)
    body = models.TextField()
    dedupe_key = models.CharField(max_length=150, unique=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    attempts = models.PositiveSmallIntegerField(default=0)
    next_attempt_at = models.DateTimeField(default=timezone.now)
    claimed_at = models.DateTimeField(null=True, blank=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    provider_ref = models.CharField(max_length=100, blank=True)
    # How a sent SMS was paid for: one of the operator's free SMS this month, or a bought credit.
    billed_as = models.CharField(max_length=10, blank=True, choices=[("free", "Free"), ("credit", "Paid credit")])
    last_error = models.TextField(blank=True)
    payment = models.ForeignKey("billing.Payment", null=True, blank=True, on_delete=models.SET_NULL)
    bill = models.ForeignKey("billing.Bill", null=True, blank=True, on_delete=models.SET_NULL)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["status", "next_attempt_at"]),
            models.Index(fields=["organization", "-created_at"]),
        ]

    def __str__(self):
        return f"{self.kind} -> {self.to_mobile} [{self.status}]"

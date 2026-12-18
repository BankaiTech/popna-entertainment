from django.conf import settings
from django.db import models


class TimeStampedModel(models.Model):
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class OrgOwnedModel(TimeStampedModel):
    """Every tenant table carries its organization. Views filter on it — never trust the client."""

    organization = models.ForeignKey("orgs.Organization", on_delete=models.PROTECT, related_name="+")

    class Meta:
        abstract = True


class AuditLog(models.Model):
    organization = models.ForeignKey("orgs.Organization", null=True, blank=True, on_delete=models.SET_NULL)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    action = models.CharField(max_length=50)
    entity = models.CharField(max_length=50)
    entity_id = models.CharField(max_length=50, blank=True)
    details = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["organization", "-created_at"])]

    def __str__(self):
        return f"{self.action} {self.entity}#{self.entity_id}"


class JobRun(models.Model):
    """Makes daily scheduled jobs idempotent: one row per (job, day)."""

    name = models.CharField(max_length=50)
    run_date = models.DateField()
    started_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    result = models.JSONField(default=dict, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["name", "run_date"], name="uniq_job_per_day")]

    def __str__(self):
        return f"{self.name} {self.run_date}"


class ClientIssue(models.Model):
    """
    A slow or failed API call reported by the app itself (phone or browser), so the platform admin can see
    where requests time out without asking users for screenshots. No personal data: the address has its
    query string removed and numbers replaced by :id; the error is the app's own short text, never a body.
    """

    class Kind(models.TextChoices):
        FAILED = "failed", "Failed"
        SLOW = "slow", "Slow"

    created_at = models.DateTimeField(auto_now_add=True)
    occurred_at = models.DateTimeField()
    organization = models.ForeignKey("orgs.Organization", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    role = models.CharField(max_length=20, blank=True)  # from the verified login, never from the app
    kind = models.CharField(max_length=10, choices=Kind.choices)
    method = models.CharField(max_length=8, blank=True)
    path = models.CharField(max_length=160, blank=True)  # e.g. /contacts/:id
    page = models.CharField(max_length=160, blank=True)  # screen the user was on, e.g. /admin/collect
    status = models.PositiveSmallIntegerField(null=True, blank=True)
    error = models.CharField(max_length=120, blank=True)  # e.g. "timeout of 30000ms exceeded", "Network Error"
    duration_ms = models.PositiveIntegerField(default=0)
    network = models.CharField(max_length=20, blank=True)  # 4g / 3g / 2g / slow-2g / wifi / unknown
    rtt_ms = models.PositiveIntegerField(null=True, blank=True)
    downlink_mbps = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    online = models.BooleanField(default=True)
    background = models.BooleanField(default=False)  # app was in the background during the call (phones pause it)
    app_version = models.CharField(max_length=40, blank=True)
    device = models.CharField(max_length=20, blank=True)  # android / iphone / windows / mac / linux / other

    class Meta:
        ordering = ["-occurred_at"]
        indexes = [models.Index(fields=["-occurred_at"]), models.Index(fields=["organization", "-occurred_at"])]


class DailySummary(OrgOwnedModel):
    """The owner's end-of-day numbers (core/daily_summary.py), saved at 8 PM so past days stay as they were."""

    date = models.DateField()
    data = models.JSONField(default=dict)
    # WhatsApp to the owner: sent once per day (a scheduler restart must not send it twice).
    whatsapp_sent_at = models.DateTimeField(null=True, blank=True)
    whatsapp_message_id = models.CharField(max_length=100, blank=True)
    whatsapp_error = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["-date"]
        constraints = [models.UniqueConstraint(fields=["organization", "date"], name="uniq_daily_summary")]


class PushSubscription(models.Model):
    """One browser / installed app that agreed to notifications (Web Push). Deleted when the push service
    says it is gone (app uninstalled, permission removed)."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="push_subscriptions")
    endpoint = models.URLField(max_length=1000, unique=True)
    p256dh = models.CharField(max_length=200)
    auth = models.CharField(max_length=100)
    user_agent = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    last_sent_at = models.DateTimeField(null=True, blank=True)

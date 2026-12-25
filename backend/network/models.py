"""Live modem / ONU status reported by the operator's own connector (connector/lcodesk_connector.py)."""
from django.db import models

from core.models import OrgOwnedModel


class NetworkConnector(OrgOwnedModel):
    """A small program at the operator's office that reads their PPPoE server / OLT and reports here.
    Only a SHA-256 of its token is kept; the token is shown once when it is made."""

    name = models.CharField(max_length=60)
    token_hash = models.CharField(max_length=64, unique=True)
    token_hint = models.CharField(max_length=4)               # last 4 characters, to tell tokens apart
    is_active = models.BooleanField(default=True)
    source = models.CharField(max_length=20, blank=True)       # what it last reported: mikrotik, olt ...
    last_report_at = models.DateTimeField(null=True, blank=True)
    last_report_devices = models.PositiveIntegerField(default=0)
    created_by = models.ForeignKey("accounts.User", null=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["name"]


class DeviceState(OrgOwnedModel):
    """One subscriber device as the network sees it (PPPoE login, ONU serial ...) and the customer it belongs to."""

    connector = models.ForeignKey(NetworkConnector, on_delete=models.CASCADE, related_name="devices")
    key = models.CharField(max_length=100)          # PPPoE user name / ONU serial: the network's own name for it
    source = models.CharField(max_length=20, blank=True)
    online = models.BooleanField(default=False)
    mac = models.CharField(max_length=17, blank=True)
    ip = models.CharField(max_length=45, blank=True)
    uptime_seconds = models.PositiveIntegerField(null=True, blank=True)
    rx_power = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)   # dBm (ONU signal)
    disabled = models.BooleanField(default=False)    # turned off on the network (e.g. PPPoE secret disabled)
    customer = models.ForeignKey("customers.Customer", null=True, blank=True, on_delete=models.SET_NULL,
                                 related_name="network_devices")
    linked_by_hand = models.BooleanField(default=False)   # the owner picked the customer: never re-matched
    last_online_at = models.DateTimeField(null=True, blank=True)
    changed_at = models.DateTimeField(null=True, blank=True)   # when online / offline last flipped

    class Meta:
        ordering = ["key"]
        constraints = [models.UniqueConstraint(fields=["connector", "key"], name="uniq_device_per_connector")]
        indexes = [models.Index(fields=["organization", "online"]), models.Index(fields=["organization", "customer"])]

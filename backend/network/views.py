"""
Live modem status.

Connector (no login; its own token):
    POST /api/network/report      Authorization: Connector <token>
        {"source": "mikrotik", "complete": true,
         "devices": [{"key": "ravi123", "online": true, "mac": "AA:BB:..", "ip": "10.0.0.5",
                      "uptime": 3600, "rx_power": -21.4, "disabled": false}, ...]}
    complete=true: the list is every device, so devices left out are marked offline.

Owner / manager:
    GET    /api/network/summary                 online / offline / not matched + connectors
    GET    /api/network/devices?online=0&matched=0&customer=<id>&search=
    PATCH  /api/network/devices/<id>            {"customer": <id> | null}  link by hand
    GET    /api/network/connectors
    POST   /api/network/connectors              {"name"} → the token, shown once
    DELETE /api/network/connectors/<id>
Field staff may read a customer's devices (?customer=<id>) to see if the line is up.

Matching a device to a customer (each report; a device linked by hand is never changed):
    key or MAC = a serial / MAC of a modem given or sold to that customer (Stock), else
    key = the customer's box / ONU number, customer ID, or mobile number.
The network passwords stay on the operator's machine; the connector only sends what is listed above.
"""
import hashlib
import hmac
import json
import re
import secrets
from decimal import Decimal, InvalidOperation

from django.core.cache import cache
from django.db import transaction
from django.db.models import Count, Q
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.http import JsonResponse
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from core.audit import audit
from core.mixins import require_org
from core.permissions import ReadWriteRoles, Roles, role_in

from .models import DeviceState, NetworkConnector

MAX_DEVICES = 20000
MAX_BODY = 6 * 1024 * 1024
MIN_INTERVAL_SECONDS = 30
STALE_MINUTES = 15          # no report for this long: the connector (or the operator's internet) is down


def _hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def _mac(value):
    raw = re.sub(r"[^0-9A-Fa-f]", "", str(value or "")).upper()
    return ":".join(raw[i:i + 2] for i in range(0, 12, 2)) if len(raw) == 12 else ""


def _decimal(value):
    try:
        d = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return d.quantize(Decimal("0.01")) if Decimal("-99") < d < Decimal("99") else None


def _matcher(org):
    """Lookups to find the customer for a device, built once per report."""
    from customers.models import Customer
    from inventory.models import StockUnit

    by_unit = {}
    for serial, mac, cust in (StockUnit.objects.filter(organization=org, customer__isnull=False)
                              .values_list("serial", "mac", "customer_id")):
        by_unit[serial.strip().upper()] = cust
        if mac:
            by_unit[mac.upper()] = cust
    by_field = {}
    for cid, stb, code, mobile in Customer.objects.filter(organization=org).values_list(
            "id", "stb_number", "customer_code", "mobile"):
        for v in (mobile, code, stb):   # later wins: box number beats customer ID beats mobile
            if v and v.strip():
                by_field[v.strip().upper()] = cid

    def find(key, mac):
        k = key.strip().upper()
        return by_unit.get(k) or (by_unit.get(mac) if mac else None) or by_field.get(k)
    return find


@csrf_exempt
def report(request):
    if request.method != "POST":
        return JsonResponse({"detail": "POST only"}, status=405)
    auth = request.META.get("HTTP_AUTHORIZATION", "")
    token = auth[len("Connector "):].strip() if auth.startswith("Connector ") else ""
    connector = (NetworkConnector.objects.select_related("organization")
                 .filter(token_hash=_hash(token), is_active=True).first() if token else None)
    if connector is None or not hmac.compare_digest(connector.token_hash, _hash(token)):
        return JsonResponse({"detail": "Unknown or switched-off connector token."}, status=401)
    org = connector.organization
    if org.status != "active" or org.subscription_state() != "active":
        return JsonResponse({"detail": "LCO Desk subscription is not active."}, status=403)
    if int(request.META.get("CONTENT_LENGTH") or 0) > MAX_BODY:
        return JsonResponse({"detail": "Report too big."}, status=413)
    if not cache.add(f"netreport:{connector.pk}", 1, MIN_INTERVAL_SECONDS):
        return JsonResponse({"detail": f"Too often. Report at most every {MIN_INTERVAL_SECONDS} seconds."}, status=429)
    try:
        body = json.loads(request.body or b"{}")
        rows = body.get("devices")
        assert isinstance(rows, list)
    except (ValueError, AssertionError, AttributeError):
        return JsonResponse({"detail": "Send JSON with a devices list."}, status=400)
    if len(rows) > MAX_DEVICES:
        return JsonResponse({"detail": f"At most {MAX_DEVICES} devices per report."}, status=400)
    source = str(body.get("source") or "")[:20]
    complete = bool(body.get("complete"))
    result = apply_report(connector, rows, source=source, complete=complete)
    return JsonResponse({"ok": True, **result})


@transaction.atomic
def apply_report(connector, rows, *, source="", complete=False, now=None):
    now = now or timezone.now()
    org = connector.organization
    find = _matcher(org)
    known = {d.key: d for d in DeviceState.objects.select_for_update().filter(connector=connector)}
    seen, new, changed, matched = set(), [], [], 0
    for row in rows:
        if not isinstance(row, dict):
            continue
        key = str(row.get("key") or "").strip()[:100]
        if not key or key in seen:
            continue
        seen.add(key)
        online = bool(row.get("online"))
        mac = _mac(row.get("mac"))
        uptime = row.get("uptime")
        values = dict(
            online=online, mac=mac, ip=str(row.get("ip") or "")[:45], source=source,
            uptime_seconds=int(uptime) if isinstance(uptime, (int, float)) and 0 <= uptime < 2**31 else None,
            rx_power=_decimal(row.get("rx_power")) if row.get("rx_power") not in (None, "") else None,
            disabled=bool(row.get("disabled")),
        )
        d = known.get(key)
        if d is None:
            d = DeviceState(organization=org, connector=connector, key=key, changed_at=now, **values)
            new.append(d)
        else:
            if d.online != online:
                d.changed_at = now
            for k, v in values.items():
                setattr(d, k, v)
            changed.append(d)
        if online:
            d.last_online_at = now
        if not d.linked_by_hand:
            d.customer_id = find(key, mac)
        matched += bool(d.customer_id)
    went_offline = 0
    if complete:
        for key, d in known.items():
            if key not in seen and d.online:
                d.online, d.changed_at = False, now
                changed.append(d)
                went_offline += 1
    DeviceState.objects.bulk_create(new, batch_size=1000)
    DeviceState.objects.bulk_update(changed, ["online", "mac", "ip", "source", "uptime_seconds", "rx_power",
                                              "disabled", "customer", "last_online_at", "changed_at"],
                                    batch_size=1000)
    connector.last_report_at, connector.last_report_devices, connector.source = now, len(seen), source
    connector.save(update_fields=["last_report_at", "last_report_devices", "source", "updated_at"])
    return {"devices": len(seen), "matched": matched, "not_matched": len(seen) - matched,
            "marked_offline": went_offline}


# ── owner screens ────────────────────────────────────────────────────────────
def connector_out(c, now=None):
    now = now or timezone.now()
    stale = c.last_report_at is None or (now - c.last_report_at).total_seconds() > STALE_MINUTES * 60
    return {"id": c.id, "name": c.name, "token_hint": c.token_hint, "is_active": c.is_active, "source": c.source,
            "last_report_at": c.last_report_at, "devices": c.last_report_devices, "reporting": not stale,
            "created_at": c.created_at}


class ConnectorViewSet(mixins.ListModelMixin, mixins.CreateModelMixin, mixins.DestroyModelMixin,
                       viewsets.GenericViewSet):
    permission_classes = [role_in(*Roles.OFFICE)]

    def get_queryset(self):
        return NetworkConnector.objects.filter(organization=require_org(self.request.user))

    def list(self, request, *args, **kwargs):
        return Response([connector_out(c) for c in self.get_queryset()])

    def create(self, request, *args, **kwargs):
        org = require_org(request.user)
        name = str(request.data.get("name") or "").strip()[:60] or "Office connector"
        if NetworkConnector.objects.filter(organization=org).count() >= 10:
            raise ValidationError({"name": "At most 10 connectors."})
        token = "lcd_" + secrets.token_urlsafe(32)
        c = NetworkConnector.objects.create(organization=org, name=name, token_hash=_hash(token),
                                            token_hint=token[-4:], created_by=request.user)
        audit(request.user, "network_connector_created", c, name=name)
        return Response({**connector_out(c), "token": token}, status=status.HTTP_201_CREATED)

    def perform_destroy(self, instance):
        audit(self.request.user, "network_connector_deleted", instance, name=instance.name)
        instance.delete()


class DeviceSerializer(serializers.ModelSerializer):
    customer_name = serializers.CharField(source="customer.name", read_only=True, default=None)
    customer_area = serializers.CharField(source="customer.area.name", read_only=True, default=None)
    customer_mobile = serializers.CharField(source="customer.mobile", read_only=True, default=None)
    connector_name = serializers.CharField(source="connector.name", read_only=True)

    class Meta:
        model = DeviceState
        fields = ["id", "key", "source", "online", "mac", "ip", "uptime_seconds", "rx_power", "disabled",
                  "customer", "customer_name", "customer_area", "customer_mobile", "linked_by_hand",
                  "last_online_at", "changed_at", "updated_at", "connector_name"]
        read_only_fields = [f for f in fields if f != "customer"]

    def validate_customer(self, value):
        if value is not None and value.organization_id != self.instance.organization_id:
            raise serializers.ValidationError("Customer not found.")
        return value

    def update(self, instance, validated_data):
        instance.customer = validated_data.get("customer")
        instance.linked_by_hand = instance.customer is not None
        instance.save(update_fields=["customer", "linked_by_hand", "updated_at"])
        return instance


class DeviceViewSet(mixins.ListModelMixin, mixins.UpdateModelMixin, viewsets.GenericViewSet):
    serializer_class = DeviceSerializer
    permission_classes = [ReadWriteRoles]
    read_roles = Roles.TENANT
    write_roles = Roles.OFFICE
    search_fields = ["key", "mac", "ip", "customer__name", "customer__mobile"]
    http_method_names = ["get", "patch", "head", "options"]

    def get_queryset(self):
        user = self.request.user
        qs = (DeviceState.objects.filter(organization=require_org(user))
              .select_related("customer", "customer__area", "connector"))
        p = self.request.query_params
        if user.role in Roles.FIELD:   # field staff: one customer's line only
            if not p.get("customer"):
                return qs.none()
        if p.get("customer"):
            qs = qs.filter(customer_id=p["customer"])
        if p.get("online") in ("0", "1"):
            qs = qs.filter(online=p["online"] == "1")
        if p.get("matched") in ("0", "1"):
            qs = qs.filter(customer__isnull=p["matched"] == "0")
        return qs.order_by("online", "-changed_at", "key")

    LIST_LIMIT = 500

    def list(self, request, *args, **kwargs):
        qs = self.filter_queryset(self.get_queryset())
        rows = list(qs[:self.LIST_LIMIT])
        return Response({"count": qs.count() if len(rows) == self.LIST_LIMIT else len(rows),
                         "results": DeviceSerializer(rows, many=True).data})


@api_view(["GET"])
@permission_classes([role_in(*Roles.OFFICE)])
def summary(request):
    org = require_org(request.user)
    agg = DeviceState.objects.filter(organization=org).aggregate(
        n_total=Count("id"), n_online=Count("id", filter=Q(online=True)),
        n_offline=Count("id", filter=Q(online=False, disabled=False)),
        n_disabled=Count("id", filter=Q(disabled=True)),
        n_not_matched=Count("id", filter=Q(customer__isnull=True)))
    c = {k[2:]: v for k, v in agg.items()}
    now = timezone.now()
    return Response({**c, "connectors": [connector_out(x, now) for x in
                                         NetworkConnector.objects.filter(organization=org)]})

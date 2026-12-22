from datetime import date, datetime, time, timedelta

from django.db.models import Count, Q
from django.utils import timezone
from rest_framework import serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response

from core.audit import audit
from core.mixins import require_org
from core.permissions import ReadWriteRoles, Roles

from .models import SmsMessage


class SmsLogSerializer(serializers.ModelSerializer):
    mobile = serializers.CharField(source="to_mobile")
    message = serializers.CharField(source="body")
    customer_name = serializers.SerializerMethodField()
    delivery = serializers.SerializerMethodField()

    class Meta:
        model = SmsMessage
        fields = ["id", "kind", "channel", "customer", "customer_name", "mobile", "language", "template_id", "message",
                  "status", "attempts", "sent_at", "created_at", "last_error", "delivery"]

    def get_customer_name(self, obj):
        return obj.customer.name if obj.customer_id else obj.recipient_name

    def get_delivery(self, obj):
        """WhatsApp only: what Meta said after sending (accepted / sent / delivered / read / failed)."""
        if obj.channel != "whatsapp" or obj.status != SmsMessage.Status.SENT or not obj.provider_ref:
            return None
        known = self.context.get("deliveries")
        if known is None:
            from core.models import WhatsAppDelivery

            known = dict(WhatsAppDelivery.objects.filter(message_id=obj.provider_ref).values_list("message_id", "status"))
        return known.get(obj.provider_ref)


class SmsPagination(PageNumberPagination):
    page_size = 50
    page_size_query_param = "page_size"
    max_page_size = 200


def _parse_day(value, name):
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        raise ValidationError({name: "Use YYYY-MM-DD."})


def _filtered(qs, p):
    """The SMS Log filters (query string, or the body of a bulk retry)."""
    for field in ("status", "kind", "language"):
        if p.get(field):
            qs = qs.filter(**{field: p[field]})
    tz = timezone.get_current_timezone()
    if p.get("from"):
        qs = qs.filter(created_at__gte=datetime.combine(_parse_day(p["from"], "from"), time.min, tz))
    if p.get("to"):
        qs = qs.filter(created_at__lt=datetime.combine(_parse_day(p["to"], "to") + timedelta(days=1), time.min, tz))
    if p.get("search"):
        term = str(p["search"]).strip()
        qs = qs.filter(Q(to_mobile__icontains=term) | Q(recipient_name__icontains=term)
                       | Q(customer__name__icontains=term))
    if p.get("customer"):
        try:
            qs = qs.filter(customer_id=int(p["customer"]))
        except (TypeError, ValueError):
            raise ValidationError({"customer": "Invalid customer."})
    return qs


class SmsLogViewSet(viewsets.ReadOnlyModelViewSet):
    """
    GET /api/sms-logs?status=failed&kind=due_reminder&language=ta&from=2026-11-01&to=2026-11-30&search=ravi
    Every SMS sent to customers — proof when a customer says "I never got the SMS".
    """

    serializer_class = SmsLogSerializer
    pagination_class = SmsPagination
    permission_classes = [ReadWriteRoles]
    read_roles = Roles.OFFICE
    write_roles = (Roles.OWNER, Roles.MANAGER)

    def get_queryset(self):
        qs = SmsMessage.objects.filter(organization=require_org(self.request.user)).select_related("customer")
        return _filtered(qs, self.request.query_params).order_by("-created_at", "-id")

    def list(self, request, *args, **kwargs):
        from core.models import WhatsAppDelivery

        page = self.paginate_queryset(self.filter_queryset(self.get_queryset()))
        refs = [m.provider_ref for m in page if m.channel == "whatsapp" and m.provider_ref]
        deliveries = dict(WhatsAppDelivery.objects.filter(message_id__in=refs).values_list("message_id", "status"))
        data = SmsLogSerializer(page, many=True, context={**self.get_serializer_context(), "deliveries": deliveries}).data
        return self.get_paginated_response(data)

    @action(detail=False, methods=["get"])
    def summary(self, request):
        """Counts for the header: today and this month."""
        org = require_org(request.user)
        today = timezone.localdate()
        base = SmsMessage.objects.filter(organization=org)

        def counts(qs):
            rows = dict(qs.values_list("status").annotate(n=Count("id")))
            return {s: rows.get(s, 0) for s in ("sent", "pending", "sending", "failed")}

        month_start = today.replace(day=1)
        return Response({
            "today": counts(base.filter(created_at__date=today)),
            "this_month": counts(base.filter(created_at__date__gte=month_start)),
        })

    @action(detail=True, methods=["post"])
    def retry(self, request, pk=None):
        """Send a failed SMS again (owner / manager)."""
        msg = self.get_object()
        if msg.status != SmsMessage.Status.FAILED:
            raise ValidationError({"detail": "Only failed SMS can be sent again."})
        result = requeue_failed(SmsMessage.objects.filter(pk=msg.pk))
        if result["skipped_cancelled"]:
            raise ValidationError({"detail": "This payment was cancelled. Its receipt cannot be sent."})
        if result["skipped_paid"]:
            raise ValidationError({"detail": "This bill is already paid. The reminder is not needed."})
        msg.refresh_from_db()
        audit(request.user, "sms_retry", msg)
        return Response(SmsLogSerializer(msg).data, status=status.HTTP_200_OK)

    @action(detail=False, methods=["post"], url_path="retry-failed")
    def retry_failed(self, request):
        """
        POST {"ids": [1, 2, 3]}   send these failed SMS again
        POST {"all": true, "kind": "...", "from": "...", "to": "...", "search": "..."}
                                  every failed SMS matching the filters (at most RETRY_LIMIT at a time)
        Receipts of cancelled payments and reminders for bills already paid are skipped.
        """
        data = request.data if isinstance(request.data, dict) else {}
        org = require_org(request.user)
        qs = SmsMessage.objects.filter(organization=org, status=SmsMessage.Status.FAILED)
        if data.get("all") is True:
            filters = {k: str(v) for k, v in data.items() if k in ("kind", "language", "from", "to", "search", "customer")}
            qs = _filtered(qs, filters)
        else:
            ids = data.get("ids")
            if not isinstance(ids, list) or not ids:
                raise ValidationError({"ids": "Pick the SMS to send again."})
            if len(ids) > RETRY_LIMIT:
                raise ValidationError({"ids": f"At most {RETRY_LIMIT} at a time."})
            try:
                ids = {int(i) for i in ids}
            except (TypeError, ValueError):
                raise ValidationError({"ids": "Invalid SMS id."})
            qs = qs.filter(id__in=ids)
        ids = list(qs.order_by("created_at").values_list("id", flat=True)[:RETRY_LIMIT])
        result = requeue_failed(SmsMessage.objects.filter(id__in=ids))
        result["balance"] = _balance(org)
        audit(request.user, "sms_retry_bulk", org, queued=result["queued"],
              skipped=result["skipped_cancelled"] + result["skipped_paid"])
        return Response(result)


RETRY_LIMIT = 1000


def _balance(org):
    """SMS that can go out now: free left this month + paid credits."""
    from orgs.billing import sms_usage

    u = sms_usage(org)
    return max(0, u["free_limit"] - u["free_used"]) + int(u["credits_left"])


def requeue_failed(qs):
    """Put failed SMS back in the outbox. Never: receipts of cancelled payments, reminders for bills paid since,
    or reminders to customers switched off since. One UPDATE ... WHERE status=failed, so a double tap or two
    managers at once cannot queue the same SMS twice."""
    from billing.models import Bill
    from customers.models import Customer

    qs = qs.filter(status=SmsMessage.Status.FAILED)
    cancelled = qs.filter(payment__status="cancelled")
    stale_reminder = qs.filter(kind=SmsMessage.Kind.DUE_REMINDER).filter(
        Q(bill__isnull=False) & ~Q(bill__status__in=[Bill.Status.UNPAID, Bill.Status.PARTIAL])
        | Q(customer__isnull=False) & ~Q(customer__status=Customer.Status.ACTIVE)
        # WhatsApp renewal reminders aren't tied to one bill: only today's can be sent again (else maybe paid)
        | Q(channel="whatsapp", created_at__lt=timezone.now() - timedelta(hours=20))
    )
    skipped_cancelled = cancelled.count()
    skip_ids = set(cancelled.values_list("id", flat=True)) | set(stale_reminder.values_list("id", flat=True))
    queued = qs.exclude(id__in=skip_ids).update(
        status=SmsMessage.Status.PENDING, attempts=0, next_attempt_at=timezone.now(), last_error="",
        claimed_at=None, updated_at=timezone.now(),
    )
    return {"queued": queued, "skipped_cancelled": skipped_cancelled,
            "skipped_paid": len(skip_ids) - skipped_cancelled}

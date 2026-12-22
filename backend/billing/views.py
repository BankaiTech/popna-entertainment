from django.db import IntegrityError, transaction
from django.db.models import Sum
from django.utils import timezone
from rest_framework import mixins, status, viewsets
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.throttling import UserRateThrottle

from core.audit import audit
from core.mixins import CappedListMixin, require_org
from customers.models import visible_customer_ids
from core.modules import has_module
from core.permissions import ReadWriteRoles, Roles, role_in

from .models import Bill, Payment
from .serializers import BillSerializer, CancelPaymentSerializer, PaymentSerializer
from .services import cancel_payment, find_client_ref, generate_bills, month_start, parse_period, record_payment


class BillViewSet(CappedListMixin, viewsets.ReadOnlyModelViewSet):
    serializer_class = BillSerializer
    permission_classes = [ReadWriteRoles]
    read_roles = (Roles.OWNER, Roles.MANAGER, Roles.AGENT)
    write_roles = Roles.OFFICE
    filterset_fields = {"status": ["exact", "in"], "customer": ["exact"], "customer__area": ["exact"],
                        "customer__plan__category": ["exact"], "due_date": ["gte", "lte"]}
    search_fields = ["customer__name", "customer__mobile", "customer__customer_code"]

    def get_queryset(self):
        org = require_org(self.request.user)
        qs = Bill.objects.filter(organization=org).select_related("customer__plan")
        visible = visible_customer_ids(self.request.user, org)
        if visible is not None:
            qs = qs.filter(customer_id__in=visible)
        period = self.request.query_params.get("period")
        if period:
            qs = qs.filter(period=parse_period(period))
        return qs

    @action(detail=False, methods=["post"])
    def generate(self, request):
        """POST /api/bills/generate {"period": "2026-11"} — creates missing bills for the month."""
        org = require_org(request.user)
        period = parse_period(request.data.get("period")) if request.data.get("period") else month_start(
            timezone.localdate()
        )
        created = generate_bills(period, organization=org)
        return Response({"period": period.strftime("%Y-%m"), "created": created})


MAX_CHECK_LIST = 200


class ReceiptPdfThrottle(UserRateThrottle):
    scope = "receipt_pdf"


class PaymentViewSet(CappedListMixin, mixins.CreateModelMixin, mixins.ListModelMixin, mixins.RetrieveModelMixin,
                     viewsets.GenericViewSet):
    """Payments are never edited or deleted — only cancelled by the owner, with a reason."""

    serializer_class = PaymentSerializer
    permission_classes = [ReadWriteRoles]
    read_roles = (Roles.OWNER, Roles.MANAGER, Roles.AGENT, Roles.TECHNICIAN)
    write_roles = (Roles.OWNER, Roles.MANAGER, Roles.AGENT)
    filterset_fields = {"method": ["exact"], "status": ["exact"], "collected_by": ["exact"], "office_check": ["exact"],
                        "customer": ["exact"], "collected_at": ["date", "date__gte", "date__lte"]}
    search_fields = ["receipt_no", "customer__name", "customer__mobile"]

    def get_queryset(self):
        user = self.request.user
        org = require_org(user)
        qs = Payment.objects.filter(organization=org).select_related(
            "customer", "customer__plan", "bill__addon__plan", "collected_by", "organization")
        if user.role in Roles.FIELD:
            qs = qs.filter(collected_by=user)  # field staff only see their own collections
        return qs

    def create(self, request, *args, **kwargs):
        if request.user.role in Roles.FIELD and not has_module(request.user, "collect"):
            raise PermissionDenied("You don't have access to collections. Ask the owner.")
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        org = request.user.organization
        client_ref = data.get("client_ref")
        # Same tap sent again (slow network retry, or the offline queue syncing twice): give back the saved one.
        already = find_client_ref(org, client_ref)
        if already is not None:
            return self._replay(already)
        visible = visible_customer_ids(request.user, org)
        if visible is not None and not visible.filter(id=data["customer"].id).exists():
            raise PermissionDenied("This customer is assigned to another collector.")
        try:
            payment = record_payment(
                user=request.user,
                customer=data["customer"],
                bill=data.get("bill"),
                amount=data["amount"],
                method=data.get("method", Payment.Method.CASH),
                latitude=data.get("latitude"),
                longitude=data.get("longitude"),
                accuracy=data.get("location_accuracy_m"),
                note=data.get("note", ""),
                discount=data.get("discount", 0),
                client_ref=client_ref,
                offline_collected_at=data.get("offline_collected_at"),
            )
        except IntegrityError:
            # Two copies of the same tap arrived at the same moment: the other one won.
            already = find_client_ref(org, client_ref)
            if already is None:
                raise
            return self._replay(already)
        return Response(self.get_serializer(payment).data, status=status.HTTP_201_CREATED)

    def _replay(self, payment):
        if payment.collected_by_id != self.request.user.id:
            raise ValidationError({"client_ref": "This receipt was saved by someone else."})
        return Response(self.get_serializer(payment).data, status=status.HTTP_200_OK)

    @action(detail=True, methods=["get"], url_path="receipt-pdf", throttle_classes=[ReceiptPdfThrottle])
    def receipt_pdf(self, request, pk=None):
        """The PDF receipt (all packs paid together), in the customer's language or ?lang=."""
        from . import receipt_pdf

        payment = self.get_object()  # same scope as the list: own operator; field staff only their own
        return receipt_pdf.response(payment, request.query_params.get("lang"))

    @action(detail=True, methods=["post"], permission_classes=[role_in(Roles.OWNER)])
    def cancel(self, request, pk=None):
        payment = self.get_object()
        body = CancelPaymentSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        payment = cancel_payment(user=request.user, payment=payment, reason=body.validated_data["reason"])
        return Response(self.get_serializer(payment).data)

    @action(detail=False, methods=["get"], url_path="to-check", permission_classes=[role_in(Roles.OWNER, Roles.MANAGER)])
    def to_check(self, request):
        """UPI / card / other receipts from field staff that the office has not confirmed yet. ?summary=1: totals only."""
        qs = (self.get_queryset().filter(status=Payment.Status.VALID, office_check=Payment.OfficeCheck.PENDING)
              .order_by("collected_at", "id"))
        totals = qs.aggregate(total=Sum("amount"))
        data = {"count": qs.count(), "total": totals["total"] or 0}
        if request.query_params.get("summary") != "1":
            data["results"] = self.get_serializer(qs[:MAX_CHECK_LIST], many=True).data
        return Response(data)

    @action(detail=False, methods=["post"], url_path="office-check", permission_classes=[role_in(Roles.OWNER, Roles.MANAGER)])
    def office_check(self, request):
        """
        POST {"ids": [..], "result": "received" | "not_received"} — the office confirms (or not) that UPI / card
        money from field staff reached the account. "Not received" moves the amount into that person's cash in hand.
        Only the owner can change a receipt that was already checked.
        """
        result = request.data.get("result")
        if result not in (Payment.OfficeCheck.RECEIVED, Payment.OfficeCheck.NOT_RECEIVED):
            raise ValidationError({"result": "Choose Received or Not received."})
        ids = request.data.get("ids")
        if (not isinstance(ids, list) or not ids or len(ids) > MAX_CHECK_LIST
                or not all(isinstance(i, int) and not isinstance(i, bool) for i in ids)):
            raise ValidationError({"ids": f"Pick 1 to {MAX_CHECK_LIST} receipts."})
        user = request.user
        org = require_org(user)
        now = timezone.now()
        updated, skipped = 0, 0
        with transaction.atomic():
            rows = (Payment.objects.select_for_update()
                    .filter(organization=org, id__in=set(ids), status=Payment.Status.VALID)
                    .exclude(office_check=Payment.OfficeCheck.NONE))
            for p in rows:
                if p.office_check == result:
                    continue
                if p.office_check != Payment.OfficeCheck.PENDING and user.role != Roles.OWNER:
                    skipped += 1  # a manager cannot overturn a decision already made
                    continue
                before = p.office_check
                p.office_check, p.office_checked_by, p.office_checked_at = result, user, now
                p.save(update_fields=["office_check", "office_checked_by", "office_checked_at", "updated_at"])
                audit(user, "payment_office_check", p, receipt=p.receipt_no, amount=str(p.amount),
                      result=result, before=before)
                updated += 1
            skipped += len(set(ids)) - len(rows)
        return Response({"updated": updated, "skipped": skipped})

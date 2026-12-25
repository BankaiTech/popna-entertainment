from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from core.mixins import OrgScopedViewSet, require_org
from core.permissions import ReadWriteRoles, Roles, role_in

from .models import Purchase, Sale, StockItem, StockUnit, Supplier
from .serializers import (
    PurchaseInSerializer, PurchaseSerializer, SaleInSerializer, SaleSerializer, StockItemSerializer,
    StockUnitSerializer, SupplierSerializer, with_on_hand,
)
from .services import create_purchase, create_sale


class SupplierViewSet(OrgScopedViewSet):
    queryset = Supplier.objects.all()
    serializer_class = SupplierSerializer
    read_roles = Roles.OFFICE
    search_fields = ["name", "mobile"]


class StockItemViewSet(OrgScopedViewSet):
    """GET /api/stock-items?barcode=890... finds the item for a scanned product barcode."""

    queryset = StockItem.objects.all()
    serializer_class = StockItemSerializer
    filterset_fields = ["category", "track_serials", "is_active", "barcode"]
    search_fields = ["name", "brand", "barcode"]

    def get_queryset(self):
        return with_on_hand(super().get_queryset())

    def perform_destroy(self, instance):
        from rest_framework.exceptions import ValidationError

        if instance.movements.exists():
            raise ValidationError({"detail": "This item has stock history. Mark it inactive instead."})
        instance.delete()


class StockUnitViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.UpdateModelMixin,
                       viewsets.GenericViewSet):
    """GET /api/stock-units?serial=ABC123 — what is this box, and is it still in stock? PATCH status=faulty."""

    serializer_class = StockUnitSerializer
    permission_classes = [ReadWriteRoles]
    read_roles = Roles.TENANT
    write_roles = Roles.OFFICE
    filterset_fields = ["item", "status", "serial", "customer", "held_by", "item__category"]
    search_fields = ["serial", "mac", "customer__name"]

    def get_queryset(self):
        qs = (StockUnit.objects.filter(organization=require_org(self.request.user))
              .select_related("item", "customer", "held_by"))
        if self.request.query_params.get("to_collect") == "1":
            # given free / on rent to customers who are no longer active: go and take them back
            qs = qs.filter(status=StockUnit.Status.ISSUED).exclude(customer__status="active")
        if self.request.query_params.get("mine") == "1":
            qs = qs.filter(held_by=self.request.user, status=StockUnit.Status.WITH_STAFF)
        return qs

    def perform_update(self, serializer):
        from .models import StockUnitEvent

        before = {f: getattr(serializer.instance, f) for f in ("mac", "note")}
        unit = serializer.save()
        changed = [f for f in before if before[f] != getattr(unit, f)]
        if changed:
            StockUnitEvent.objects.create(organization=unit.organization, unit=unit, kind=StockUnitEvent.Kind.EDITED,
                                          by=self.request.user, note=", ".join(f"{f}: {getattr(unit, f) or '-'}"
                                                                               for f in changed)[:200])

    def get_permissions(self):
        if self.action in ("move", "history"):
            return [role_in(*Roles.TENANT)()]
        return super().get_permissions()

    @action(detail=True, methods=["post"])
    def move(self, request, pk=None):
        from accounts.models import User
        from customers.models import Customer

        from .units import move

        unit = self.get_object()
        org = unit.organization
        customer = staff = None
        if request.data.get("customer_id"):
            customer = Customer.objects.filter(organization=org, pk=request.data.get("customer_id")).first()
            if customer is None:
                raise ValidationError({"customer_id": "Customer not found."})
        if request.data.get("staff_id"):
            staff = User.objects.filter(organization=org, pk=request.data.get("staff_id")).first()
            if staff is None:
                raise ValidationError({"staff_id": "Staff not found."})
        unit = move(unit, request.user, str(request.data.get("action", "")), customer=customer, staff=staff,
                    condition=str(request.data.get("condition", "good")), note=str(request.data.get("note", "")))
        return Response(StockUnitSerializer(unit).data)

    @action(detail=True, methods=["get"])
    def history(self, request, pk=None):
        from .serializers import StockUnitEventSerializer

        unit = self.get_object()
        events = unit.events.select_related("customer", "staff", "by")[:100]
        return Response(StockUnitEventSerializer(events, many=True).data)


class _DocViewSet(mixins.CreateModelMixin, mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    permission_classes = [ReadWriteRoles]
    read_roles = Roles.OFFICE
    write_roles = Roles.OFFICE


class PurchaseViewSet(_DocViewSet):
    serializer_class = PurchaseSerializer
    search_fields = ["bill_no", "supplier__name"]
    filterset_fields = {"bill_date": ["gte", "lte"], "supplier": ["exact"]}

    def get_queryset(self):
        return (Purchase.objects.filter(organization=require_org(self.request.user))
                .select_related("supplier").prefetch_related("lines__item"))

    def create(self, request, *args, **kwargs):
        body = PurchaseInSerializer(data=request.data, context={"request": request})
        body.is_valid(raise_exception=True)
        purchase = create_purchase(user=request.user, org=require_org(request.user), **body.validated_data)
        return Response(PurchaseSerializer(purchase).data, status=status.HTTP_201_CREATED)


class SaleViewSet(_DocViewSet):
    serializer_class = SaleSerializer
    search_fields = ["invoice_no", "customer_name", "customer_mobile"]
    filterset_fields = {"sale_date": ["gte", "lte"], "customer": ["exact"], "payment_method": ["exact"]}

    def get_queryset(self):
        return Sale.objects.filter(organization=require_org(self.request.user)).prefetch_related("lines__item")

    def create(self, request, *args, **kwargs):
        body = SaleInSerializer(data=request.data, context={"request": request})
        body.is_valid(raise_exception=True)
        sale = create_sale(user=request.user, org=require_org(request.user), **body.validated_data)
        return Response(SaleSerializer(sale).data, status=status.HTTP_201_CREATED)

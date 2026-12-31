from datetime import timedelta

from django.db.models import Count, DecimalField, F, OuterRef, Prefetch, Q, Subquery, Sum, Value
from django.db.models.functions import Coalesce
from django.utils import timezone
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.db import transaction
from rest_framework import status
from rest_framework.decorators import action, api_view, permission_classes
from rest_framework.response import Response
from rest_framework.exceptions import PermissionDenied, ValidationError

from billing.models import Bill, Payment
from billing.services import (ensure_this_months_bill, generate_bills, month_start, refresh_due_dates,
                              reprice_open_bills)
from core.audit import audit
from core.mixins import OrgScopedViewSet, require_org
from core.permissions import Roles, role_in

from accounts.models import User
from core.validators import normalize_mobile

from .models import Area, Customer, Plan, Provider, visible_customer_ids
from .serializers import AreaSerializer, CustomerSerializer, PlanSerializer, ProviderSerializer


class AreaViewSet(OrgScopedViewSet):
    queryset = Area.objects.all()
    serializer_class = AreaSerializer
    search_fields = ["name"]


class ProviderViewSet(OrgScopedViewSet):
    """Mounted at /api/products — the React app's name for providers (GTPL, RailWire...)."""

    queryset = Provider.objects.all()
    serializer_class = ProviderSerializer
    filterset_fields = ["category", "is_active"]
    search_fields = ["name"]

    def perform_update(self, serializer):
        old_name, old_cutoff = serializer.instance.name, serializer.instance.cutoff_day
        with transaction.atomic():
            provider = serializer.save()
            # Plans point to their provider by name: keep them linked after a rename.
            if provider.name != old_name:
                Plan.objects.filter(organization=provider.organization, provider__iexact=old_name).update(
                    provider=provider.name)
            if provider.category == "cable" and provider.cutoff_day != old_cutoff:
                refresh_due_dates(provider)

    def perform_destroy(self, instance):
        if Plan.objects.filter(organization=instance.organization, provider__iexact=instance.name).exists():
            raise ValidationError({"detail": "Plans use this provider. Mark it inactive instead."})
        instance.delete()


class PlanViewSet(OrgScopedViewSet):
    queryset = Plan.objects.all()
    serializer_class = PlanSerializer
    filterset_fields = ["category", "provider", "is_active"]
    search_fields = ["provider", "name"]
    MAX_BULK = 30

    @action(detail=False, methods=["post"], url_path="bulk")
    def bulk(self, request):
        """
        Add several plans of one provider in one go: {"provider": "GTPL", "plans": [{name, price, gst_rate}, ...]}.
        All or nothing: if one row is wrong (or the plan limit is reached), nothing is saved and the answer
        names the row.
        """
        rows = request.data.get("plans")
        provider = request.data.get("provider")
        if not isinstance(rows, list) or not rows:
            raise ValidationError({"plans": "Add at least one plan."})
        if len(rows) > self.MAX_BULK:
            raise ValidationError({"plans": f"Add up to {self.MAX_BULK} plans at a time."})
        created = []
        with transaction.atomic():
            for number, row in enumerate(rows, start=1):
                if not isinstance(row, dict):
                    raise ValidationError({"plans": f"Plan {number}: wrong format."})
                serializer = self.get_serializer(data={**row, "provider": provider or row.get("provider")})
                if not serializer.is_valid():
                    errors = serializer.errors
                    detail = errors.get("detail") or errors.get("non_field_errors") or next(iter(errors.values()))
                    text = detail[0] if isinstance(detail, list) else detail
                    name = row.get("name") or row.get("plan_name") or ""
                    raise ValidationError({"detail": f"Plan {number} ({name}): {text}", "row": number})
                self.perform_create(serializer)
                created.append(serializer.data)
        return Response(created, status=status.HTTP_201_CREATED)

    def perform_destroy(self, instance):
        if instance.customers.exists():
            raise ValidationError({"detail": "Customers use this plan. Mark it inactive instead."})
        instance.delete()


class CustomerViewSet(OrgScopedViewSet):
    """Mounted at /api/contacts (what the React app calls) and /api/customers."""

    queryset = Customer.objects.select_related("plan", "area", "organization")
    serializer_class = CustomerSerializer
    filterset_fields = {"status": ["exact"], "area": ["exact"], "plan": ["exact"], "plan__category": ["exact"]}
    search_fields = ["name", "mobile", "customer_code", "box_number", "stb_number", "can_caf_id"]
    ordering_fields = ["name", "created_at"]

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        # Customer names, mobiles and addresses: only field staff whose work needs them
        # (the Customers page, or Collect to find who is paying). A technician gets customer
        # details through the complaint given to them, not the whole list.
        from core.modules import has_module

        user = request.user
        if user.role in Roles.FIELD and not (has_module(user, "contacts") or has_module(user, "collect")):
            raise PermissionDenied("You do not have the Customers page. Ask your owner.")

    def get_queryset(self):
        # Latest bill per customer = its current bill (cable: this month; internet: current renewal).
        since = timezone.localdate() - timedelta(days=70)
        qs = super().get_queryset()
        visible = visible_customer_ids(self.request.user, self.request.user.organization)
        if visible is not None:
            qs = qs.filter(id__in=visible)
        # ?collector=<user id> or ?collector=none (customers shared by all field staff)
        collector = self.request.query_params.get("collector")
        if collector == "none":
            qs = qs.filter(collectors__isnull=True)
        elif collector and collector.isdigit():
            qs = qs.filter(collectors__id=int(collector))
        from billing.models import PaySticker

        from billing.packs import EARLY_RENEW_DAYS

        from .models import CustomerAddon

        qs = qs.annotate(sticker_number=Subquery(
            PaySticker.objects.filter(customer=OuterRef("pk"), is_void=False).values("number")[:1]))
        # OTT / IPTV packs that can be paid now (ending within 15 days, ended, or not started): Collect lists them
        # even when the main plan is paid.
        soon = timezone.localdate() + timedelta(days=EARLY_RENEW_DAYS)
        qs = qs.annotate(packs_due=Coalesce(Subquery(
            CustomerAddon.objects.filter(customer=OuterRef("pk"), is_active=True)
            .filter(Q(valid_until__isnull=True) | Q(valid_until__lte=soon))
            .values("customer").annotate(n=Count("id")).values("n")[:1]), 0))
        # Cable: what is still unpaid from EARLIER months (this month is in balance_amount). Collect shows it and
        # lets the agent take last month + this month together (billing/months.py).
        this_month = month_start(timezone.localdate())
        old = (Bill.objects.filter(customer=OuterRef("pk"), addon__isnull=True, period__lt=this_month,
                                   status__in=[Bill.Status.UNPAID, Bill.Status.PARTIAL])
               .values("customer")
               .annotate(due=Sum(F("amount_due") - F("discount") - F("amount_paid"))).values("due")[:1])
        qs = qs.annotate(older_due=Coalesce(Subquery(old, output_field=DecimalField(max_digits=12, decimal_places=2)),
                                            Value(Decimal("0")), output_field=DecimalField(max_digits=12, decimal_places=2)))
        return qs.prefetch_related(
            "collectors",
            Prefetch("bills", queryset=Bill.objects.filter(period__gte=since, addon__isnull=True).exclude(status="cancelled")
                     .order_by("-period"), to_attr="current_bills"),
            Prefetch(
                "payments",
                queryset=Payment.objects.filter(bill__period__gte=since, status=Payment.Status.VALID)
                .select_related("collected_by")
                .order_by("-collected_at"),
                to_attr="current_payments",
            ),
        )

    @action(detail=True, methods=["post", "delete"], url_path="sticker",
            permission_classes=[role_in(Roles.OWNER, Roles.MANAGER, Roles.AGENT)])
    def sticker(self, request, pk=None):
        """POST {code}: link the scanned / typed QR sticker. DELETE (?void=1 for lost / damaged): office only."""
        from billing import online

        customer = self.get_object()
        if request.method == "POST":
            sticker = online.link_sticker(user=request.user, customer=customer, code=request.data.get("code", ""))
            return Response({"sticker_number": sticker.number})
        if request.user.role not in Roles.OFFICE:
            raise PermissionDenied("Only the owner or manager can remove a sticker.")
        online.unlink_sticker(user=request.user, customer=customer,
                              void=str(request.query_params.get("void", "")).lower() in ("1", "true"))
        return Response({"sticker_number": None})

    # ── Broadband packs: main plan + OTT / IPTV add-ons, each with its own expiry (billing/packs.py) ──

    @action(detail=True, methods=["get", "post"], url_path="packs",
            permission_classes=[role_in(Roles.OWNER, Roles.MANAGER, Roles.AGENT)])
    def packs(self, request, pk=None):
        """GET: the packs with expiry, amount and whether they can be paid now (ticked).
        POST {packs: [keys], method, latitude, longitude, location_accuracy_m, note}: collect them together,
        one receipt per pack sharing one group (full amounts; needs internet)."""
        from billing import packs as packs_mod
        from billing.models import Payment
        from billing.serializers import PaymentSerializer
        from core.modules import has_module

        customer = self.get_object()
        if customer.is_cable:
            return Response({"packs": []})
        if request.method == "GET":
            return Response({"packs": packs_mod.serialize(packs_mod.packs(customer))})
        if request.user.role in Roles.FIELD and not has_module(request.user, "collect"):
            raise PermissionDenied("You don't have access to collections. Ask the owner.")
        keys = request.data.get("packs")
        if not isinstance(keys, list) or not all(isinstance(k, str) for k in keys):
            raise ValidationError({"packs": "Choose the packs to collect."})
        method = request.data.get("method", Payment.Method.CASH)
        if method not in (Payment.Method.CASH, Payment.Method.UPI, Payment.Method.CARD, Payment.Method.OTHER):
            raise ValidationError({"method": "Choose cash, UPI, card or other."})
        lat = _coord(request.data.get("latitude"), 90, "latitude")
        lng = _coord(request.data.get("longitude"), 180, "longitude")
        acc = request.data.get("location_accuracy_m", request.data.get("accuracy"))
        try:
            acc = None if acc in (None, "") else max(0.0, min(float(acc), 100000.0))
        except (TypeError, ValueError):
            acc = None
        payments = packs_mod.collect(
            user=request.user, customer=customer, keys=keys[:10], method=method,
            latitude=lat, longitude=lng, accuracy=acc, note=str(request.data.get("note", ""))[:200])
        data = PaymentSerializer(payments, many=True, context={"request": request}).data
        return Response({"payments": data, "total": str(sum(p.amount for p in payments)),
                         "group_ref": payments[0].group_ref}, status=201)

    # ── Cable: several unpaid months together (billing/months.py) ──

    @action(detail=True, methods=["get", "post"], url_path="months",
            permission_classes=[role_in(Roles.OWNER, Roles.MANAGER, Roles.AGENT)])
    def months(self, request, pk=None):
        """GET: unpaid / part-paid cable months, oldest first, and first_month (earliest month LCO Desk knows).
        POST {bill_ids: [...], old_dues: [{period: 'YYYY-MM', amount}], amount, method, latitude, longitude,
        location_accuracy_m, note}: one collection (old dues = months before the customer was in LCO Desk),
        applied to the oldest month first; one receipt per month sharing one group, one message to the customer."""
        from billing import months as months_mod
        from billing.serializers import PaymentSerializer
        from core.modules import has_module

        customer = self.get_object()
        if request.method == "GET":
            due = months_mod.due_months(customer)
            first = months_mod.first_month(customer) if customer.is_cable else None
            return Response({"months": months_mod.serialize(due),
                             "first_month": first.isoformat() if first else None,
                             "monthly_amount": str(customer.monthly_amount())})
        if request.user.role in Roles.FIELD and not has_module(request.user, "collect"):
            raise PermissionDenied("You don't have access to collections. Ask the owner.")
        ids = request.data.get("bill_ids")
        if not isinstance(ids, list) or not all(isinstance(i, int) and not isinstance(i, bool) for i in ids):
            raise ValidationError({"bill_ids": "Choose the months to collect."})
        method = request.data.get("method", Payment.Method.CASH)
        if method not in (Payment.Method.CASH, Payment.Method.UPI, Payment.Method.CARD, Payment.Method.OTHER):
            raise ValidationError({"method": "Choose cash, UPI, card or other."})
        lat = _coord(request.data.get("latitude"), 90, "latitude")
        lng = _coord(request.data.get("longitude"), 180, "longitude")
        acc = request.data.get("location_accuracy_m", request.data.get("accuracy"))
        try:
            acc = None if acc in (None, "") else max(0.0, min(float(acc), 100000.0))
        except (TypeError, ValueError):
            acc = None
        payments = months_mod.collect_months(
            user=request.user, customer=customer, bill_ids=ids, amount=request.data.get("amount"), method=method,
            latitude=lat, longitude=lng, accuracy=acc, note=str(request.data.get("note", ""))[:200],
            old_dues=request.data.get("old_dues") or None)
        data = PaymentSerializer(payments, many=True, context={"request": request}).data
        return Response({"payments": data, "total": str(sum(p.amount for p in payments)),
                         "group_ref": payments[0].group_ref}, status=201)

    @action(detail=True, methods=["get", "post"], url_path="addons",
            permission_classes=[role_in(Roles.OWNER, Roles.MANAGER)])
    def addons(self, request, pk=None):
        """GET: this connection's OTT / IPTV packs. POST {plan, valid_until}: add a pack (an add-on plan).
        valid_until = when the pack the customer already has ends (empty: not started, paid from today)."""
        from .models import CustomerAddon, Plan

        customer = self.get_object()
        if request.method == "POST":
            if customer.is_cable:
                raise ValidationError({"plan": "Add-on packs are for broadband connections."})
            plan_id = str(request.data.get("plan", ""))
            plan = (Plan.objects.filter(organization=customer.organization, pk=int(plan_id), is_addon=True,
                                        is_active=True).first() if plan_id.isdigit() else None)
            if plan is None:
                raise ValidationError({"plan": "Choose an add-on pack (OTT / IPTV plan)."})
            if customer.addons.filter(plan=plan, is_active=True).exists():
                raise ValidationError({"plan": "This connection already has this pack."})
            CustomerAddon.objects.create(organization=customer.organization, customer=customer, plan=plan,
                                                 valid_until=_date_or_none(request.data.get("valid_until")))
            audit(request.user, "addon_added", customer, pack=str(plan))
        return Response(_addons(customer), status=201 if request.method == "POST" else 200)

    @action(detail=True, methods=["patch", "delete"], url_path=r"addons/(?P<addon_id>\d+)",
            permission_classes=[role_in(Roles.OWNER, Roles.MANAGER)])
    def addon(self, request, pk=None, addon_id=None):
        """PATCH {valid_until}: correct a pack's end date. DELETE: stop the pack (its history stays)."""
        customer = self.get_object()
        addon = customer.addons.filter(pk=addon_id, is_active=True).first()
        if addon is None:
            raise ValidationError({"detail": "Pack not found."})
        if request.method == "DELETE":
            from billing.models import Bill

            addon.is_active = False
            addon.save(update_fields=["is_active", "updated_at"])
            # Its renewal bill nobody paid towards goes too (part-paid bills stay, to settle or cancel).
            Bill.objects.filter(addon=addon, status=Bill.Status.UNPAID, amount_paid=0).update(
                status=Bill.Status.CANCELLED)
            audit(request.user, "addon_removed", customer, pack=str(addon.plan))
        else:
            addon.valid_until = _date_or_none(request.data.get("valid_until"))
            addon.save(update_fields=["valid_until", "updated_at"])
            audit(request.user, "addon_date_changed", customer, pack=str(addon.plan),
                  valid_until=str(addon.valid_until))
        return Response(_addons(customer))

    def perform_create(self, serializer):
        super().perform_create(serializer)
        ensure_this_months_bill(serializer.instance)
        audit(self.request.user, "customer_created", serializer.instance)

    def perform_update(self, serializer):
        before = serializer.instance
        old_plan, old_discount, old_status = before.plan_id, before.permanent_discount, before.status
        with transaction.atomic():
            customer = serializer.save()
            if customer.status != old_status:
                ensure_this_months_bill(customer)  # switched back on: bill this month
            # New plan or permanent discount: this month's unpaid bill must ask for the new amount.
            if customer.plan_id != old_plan or customer.permanent_discount != old_discount:
                reprice_open_bills(customer)
        # The answer must show the bill as it is now, not the copy loaded before saving.
        for attr in ("current_bills", "current_payments"):
            customer.__dict__.pop(attr, None)

    IMPORT_MAX_ROWS = 3000
    IMPORT_FIELDS = (
        "customer_code", "name", "mobile", "stb_number", "box_number", "can_caf_id", "area_name",
        "address_line1", "address_line2", "city", "pincode", "notes", "sms_language", "status",
    )

    @staticmethod
    def _collector_ids(raw, staff_ids):
        """'7' / '7, 8' / 7 / [7, 8] -> ([7, 8], None). Empty = nobody assigned (all field staff see it)."""
        if raw in (None, ""):
            return [], None
        parts = raw if isinstance(raw, list) else str(raw).replace(";", ",").replace("/", ",").split(",")
        ids = []
        for part in parts:
            text = str(part).strip()
            if text.endswith(".0"):  # Excel stores 7 as 7.0
                text = text[:-2]
            if not text:
                continue
            if not text.isdigit():
                return None, f"Collector ID '{text}' is not a number."
            if int(text) not in staff_ids:
                return None, f"Collector ID {text} is not an active agent or technician of your business."
            if int(text) not in ids:
                ids.append(int(text))
        return ids, None

    @action(detail=False, methods=["post"], url_path="import")
    def import_rows(self, request):
        """
        POST /api/contacts/import   {"rows": [...], "dry_run": true|false}
        Each row: name, mobile (optional), stb_number, provider + plan, or monthly_amount
        (finds the one active plan with that price), area_name, address_line1, notes, status, sms_language.
        Rows with problems are reported and skipped; the others are created.
        A customer whose STB / box number is already in the system is skipped, so re-uploading is safe.
        """
        org = require_org(request.user)
        rows = request.data.get("rows")
        dry_run = bool(request.data.get("dry_run"))
        if not isinstance(rows, list) or not rows:
            raise ValidationError({"rows": "Send a non-empty list of rows."})
        if len(rows) > self.IMPORT_MAX_ROWS:
            raise ValidationError({"rows": f"At most {self.IMPORT_MAX_ROWS} rows per upload."})

        plans = list(Plan.objects.filter(organization=org, is_active=True))
        existing_devices = {
            v.strip().upper()
            for v in Customer.objects.filter(organization=org).values_list("stb_number", flat=True)
            if v and v.strip()
        }
        seen_devices: set[str] = set()
        # Rows without an STB number: the same name + mobile again is the same customer (re-upload).
        existing_people = {
            (n.strip().lower(), m) for n, m in Customer.objects.filter(organization=org).exclude(mobile="")
            .values_list("name", "mobile")
        }
        seen_people: set[tuple] = set()
        created, skipped, errors = 0, [], []
        staff_ids = set(User.objects.filter(organization=org, role__in=Roles.FIELD, is_active=True)
                        .values_list("id", flat=True))

        def find_plan(row):
            provider = str(row.get("provider") or "").strip().lower()
            name = str(row.get("plan") or "").strip().lower()
            pool = [p for p in plans if not provider or p.provider.lower() == provider]
            if name:
                match = [p for p in pool if p.name.lower() == name]
                return (match[0], None) if match else (None, f"No active plan named '{row.get('plan')}'.")
            raw = str(row.get("monthly_amount") or "").replace("₹", "").replace(",", "").strip()
            if not raw:
                return None, "Give a plan or a monthly amount."
            try:
                amount = Decimal(raw)
            except InvalidOperation:
                return None, f"Monthly amount '{raw}' is not a number."
            # The amount a customer pays = price incl. GST; the price before GST is accepted too.
            match = [p for p in pool if p.price_with_gst == amount] or [p for p in pool if p.price == amount]
            if len(match) == 1:
                return match[0], None
            if not match:
                return None, f"No active plan costs Rs.{amount}. Add one in Settings > Providers & Plans."
            return None, f"{len(match)} plans cost Rs.{amount}. Add the Plan column for this row."

        for number, row in enumerate(rows, start=1):
            if not isinstance(row, dict):
                errors.append({"row": number, "name": "", "error": "Row is not an object."})
                continue
            name = str(row.get("name") or "").strip()
            device = str(row.get("stb_number") or "").strip().upper()
            if device and (device in existing_devices or device in seen_devices):
                skipped.append({"row": number, "name": name, "reason": f"STB {device} is already added."})
                continue
            person = (name.lower(), normalize_mobile(str(row.get("mobile") or "")))
            if not device and person[1] and (person in existing_people or person in seen_people):
                skipped.append({"row": number, "name": name, "reason": "Same name and mobile is already added."})
                continue
            plan, problem = find_plan(row)
            if problem:
                errors.append({"row": number, "name": name, "error": problem})
                continue
            collector_ids, problem = self._collector_ids(row.get("collector_ids"), staff_ids)
            if problem:
                errors.append({"row": number, "name": name, "error": problem})
                continue
            data = {k: row[k] for k in self.IMPORT_FIELDS if row.get(k) not in (None, "")}
            data["plan_id"] = plan.id
            data["collector_ids"] = collector_ids
            serializer = CustomerSerializer(data=data, context={"request": request, "bulk_import": True})
            if not serializer.is_valid():
                msg = "; ".join(f"{field}: {' '.join(map(str, errs))}" for field, errs in serializer.errors.items())
                errors.append({"row": number, "name": name, "error": msg})
                continue
            if device:
                seen_devices.add(device)
            if person[1]:
                seen_people.add(person)
            if not dry_run:
                with transaction.atomic():
                    serializer.save(organization=org)
            created += 1

        if not dry_run and created:
            if timezone.localdate().day >= settings.BILL_GENERATION_DAY:
                generate_bills(month_start(timezone.localdate()), organization=org)  # bill the new customers now
            audit(request.user, "customers_imported", org, created=created, skipped=len(skipped), errors=len(errors))
        return Response({"dry_run": dry_run, "created": created, "skipped": skipped, "errors": errors})

    def perform_destroy(self, instance):
        if self.request.user.role != Roles.OWNER:
            raise PermissionDenied("Only the owner can delete customers.")
        if instance.bills.exists():
            raise ValidationError({"detail": "This customer has bills. Mark them Inactive instead."})
        audit(self.request.user, "customer_deleted", instance, name=instance.name)
        instance.delete()


@api_view(["GET"])
@permission_classes([role_in(*Roles.OFFICE)])
def cutoff_list(request):
    """
    GET /api/connections/cutoff — who should be switched off in the provider's portal today.
    Cable: unpaid after this month's cut-off date. Internet: plan expired.
    """
    org = require_org(request.user)
    today = timezone.localdate()
    rows = []
    cable_bills = (
        Bill.objects.filter(organization=org, period=month_start(today), due_date__lt=today,
                            status__in=[Bill.Status.UNPAID, Bill.Status.PARTIAL],
                            customer__status=Customer.Status.ACTIVE, customer__plan__category="cable")
        .select_related("customer__plan", "customer__area")
    )
    for b in cable_bills:
        c = b.customer
        rows.append({"customer_id": c.id, "name": c.name, "mobile": c.mobile, "provider": c.plan.provider,
                     "category": "cable", "area": c.area.name if c.area else None, "box_number": c.box_number,
                     "since": b.due_date, "balance": str(b.balance)})
    expired = Customer.objects.filter(
        organization=org, status=Customer.Status.ACTIVE, plan__category="internet", valid_until__lt=today
    ).select_related("plan", "area")
    for c in expired:
        rows.append({"customer_id": c.id, "name": c.name, "mobile": c.mobile, "provider": c.plan.provider,
                     "category": "internet", "area": c.area.name if c.area else None, "box_number": c.box_number,
                     "since": c.valid_until, "balance": None})
    return Response({"date": today, "count": len(rows), "customers": rows})


def _date_or_none(value):
    from datetime import date

    if value in (None, ""):
        return None
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        raise ValidationError({"valid_until": "Enter a date like 2026-12-31."}) from None


def _addons(customer):
    from billing.packs import plan_label

    return [{"id": a.id, "plan": a.plan_id, "name": plan_label(a.plan), "price": str(a.price()),
             "validity_days": a.validity_days(),
             "valid_until": a.valid_until.isoformat() if a.valid_until else None}
            for a in customer.addons.filter(is_active=True).select_related("plan")]


def _coord(value, limit, field):
    from decimal import Decimal, InvalidOperation

    if value in (None, ""):
        return None
    try:
        d = Decimal(str(value)).quantize(Decimal("0.000001"))
    except (InvalidOperation, ValueError):
        raise ValidationError({field: "Invalid location."}) from None
    if not -limit <= d <= limit:
        raise ValidationError({field: "Invalid location."})
    return d

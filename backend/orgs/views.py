import logging

from django.conf import settings
from django.db.models import Count, Q, Sum
from django.http import HttpResponseRedirect
from django.utils import timezone
from datetime import timedelta
import uuid

from rest_framework import mixins, status, viewsets
from rest_framework.permissions import AllowAny
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.decorators import (
    action, api_view, authentication_classes, parser_classes, permission_classes, throttle_classes,
)
from rest_framework.parsers import FormParser, MultiPartParser
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from billing.models import Bill, Payment
from portal.auth import NoAuth
from billing.services import month_start
from core.parsers import ObjectJSONParser
from core.audit import audit
from core.mixins import require_org_member
from core.permissions import ReadWriteRoles, Roles, role_in
from customers.models import Customer

from . import signup_notify
from .models import Distributor, Organization, PlatformPayment, SignupRequest
from . import billing as platform_billing
from .pricing import plan_summary
from . import cashfree, payu
from .services import delete_organization, generate_password

log = logging.getLogger(__name__)
from .serializers import (
    PlatformPaymentClaimSerializer,
    PlatformPaymentSerializer,
    PublicSignupSerializer,
    SignupRequestSerializer,
    DistributorOrganizationSerializer,
    DistributorSerializer,
    OrganizationOwnerSerializer,
    OrganizationSerializer,
    OrganizationStatusSerializer,
)


class DistributorViewSet(viewsets.ModelViewSet):
    queryset = Distributor.objects.all()
    serializer_class = DistributorSerializer
    permission_classes = [role_in(Roles.PLATFORM_ADMIN)]
    search_fields = ["name", "mobile"]


class OrganizationViewSet(viewsets.ModelViewSet):
    permission_classes = [ReadWriteRoles]
    # Field staff read their own operator (modules, subscription, terminology); only owners+ change it.
    read_roles = (Roles.PLATFORM_ADMIN, Roles.DISTRIBUTOR, Roles.OWNER, Roles.MANAGER, Roles.AGENT, Roles.TECHNICIAN)
    write_roles = (Roles.PLATFORM_ADMIN, Roles.DISTRIBUTOR, Roles.OWNER)
    search_fields = ["name", "code"]
    filterset_fields = ["status", "distributor"]

    def get_queryset(self):
        user = self.request.user
        qs = Organization.objects.select_related("distributor")
        if user.role == Roles.PLATFORM_ADMIN:
            return qs
        if user.role == Roles.DISTRIBUTOR:
            return qs.filter(distributor=user.distributor)
        return qs.filter(pk=user.organization_id)

    def get_serializer_class(self):
        role = self.request.user.role
        if role in (Roles.OWNER, Roles.MANAGER, Roles.AGENT, Roles.TECHNICIAN):
            return OrganizationOwnerSerializer
        if role == Roles.DISTRIBUTOR:
            return DistributorOrganizationSerializer
        return OrganizationSerializer

    def perform_create(self, serializer):
        user = self.request.user
        if user.role == Roles.OWNER:
            raise PermissionDenied("Owners cannot create operators.")
        if user.role == Roles.DISTRIBUTOR:
            # Stays disabled until the app owner sets the subscription and activates it.
            obj = serializer.save(distributor=user.distributor, status=Organization.Status.DISABLED)
        else:
            obj = serializer.save()
        # The sign-up request from this person is done: it should not stay "New" in the list.
        if obj.owner_mobile:
            SignupRequest.objects.filter(mobile=obj.owner_mobile, status__in=[
                SignupRequest.Status.NEW, SignupRequest.Status.CONTACTED]).update(status=SignupRequest.Status.JOINED)
        audit(user, "organization_created", obj)

    def update(self, request, *args, **kwargs):
        if request.user.role == Roles.DISTRIBUTOR:
            # A distributor sets up an operator once. After that, payment details (UPI ID), alert mobiles and
            # field rules belong to the operator's owner: a distributor must never be able to redirect payments.
            raise PermissionDenied("Distributors cannot change an operator after it is created. "
                                   "The operator's owner or LCO Desk can.")
        return super().update(request, *args, **kwargs)

    def perform_update(self, serializer):
        user = self.request.user
        obj = serializer.save()
        audit(user, "organization_updated", obj, fields=",".join(sorted(serializer.validated_data)))

    def destroy(self, request, *args, **kwargs):
        """
        DELETE /api/organizations/{id}?confirm=<CODE> — app owner only, and only for an operator that is
        disabled or suspended. Removes the operator and ALL its data permanently.
        """
        if request.user.role != Roles.PLATFORM_ADMIN:
            raise PermissionDenied("Only the app owner can delete an operator.")
        org = self.get_object()
        if org.status == Organization.Status.ACTIVE:
            raise ValidationError({"detail": "Disable or suspend this operator before deleting it."})
        if (request.query_params.get("confirm") or "").strip().lower() != org.code.lower():
            raise ValidationError({"confirm": f"Type the operator code {org.code} to confirm."})
        counts = delete_organization(org, by_user=request.user)
        return Response({"deleted": True, "rows": counts})

    @action(detail=True, methods=["post"], url_path="reset-owner-password",
            permission_classes=[role_in(Roles.PLATFORM_ADMIN)])
    def reset_owner_password(self, request, pk=None):
        """
        POST {"password": "<optional>"} — sets a new password for the operator's owner login and returns it ONCE.
        Passwords are stored hashed, so the old one can never be shown.
        """
        org = self.get_object()
        from accounts.models import User

        owner = User.objects.filter(organization=org, role=Roles.OWNER).order_by("id").first()
        if owner is None:
            raise ValidationError({"detail": "This operator has no owner login."})
        password = (request.data.get("password") or "").strip() or generate_password()
        try:
            validate_password(password, owner)
        except DjangoValidationError as exc:
            raise ValidationError({"password": list(exc.messages)})
        owner.set_password(password)
        owner.save(update_fields=["password"])
        from accounts.authentication import end_all_sessions

        end_all_sessions(owner)
        audit(request.user, "owner_password_reset", org, username=owner.username)
        return Response({"username": owner.username, "password": password})

    @action(detail=True, methods=["get", "post"], url_path="whatsapp-customers",
            permission_classes=[role_in(Roles.PLATFORM_ADMIN, Roles.OWNER, Roles.MANAGER)])
    def whatsapp_customers(self, request, pk=None):
        """GET: counts for the dialog. POST {language, switch_on, include_opted_out}: one WhatsApp language for
        all this operator's customers, and WhatsApp switched on (the app owner may also allow it here)."""
        from notifications import customer_whatsapp as cw

        org = self.get_object()
        if request.method == "GET":
            return Response(cw.summary(org))
        d = request.data
        return Response(cw.apply_to_all(
            org, request.user, language=str(d.get("language") or ""), switch_on=bool(d.get("switch_on")),
            include_opted_out=bool(d.get("include_opted_out")), platform=request.user.role == Roles.PLATFORM_ADMIN))

    @action(detail=True, methods=["post"], url_path="support-view",
            permission_classes=[role_in(Roles.PLATFORM_ADMIN)])
    def support_view(self, request, pk=None):
        """POST: a 30-minute read-only login to this operator's owner account, for LCO Desk support.
        The owner's password and sessions are not touched; the visit is listed for the owner."""
        from .support_view import issue

        return Response(issue(self.get_object(), request.user))

    @action(detail=True, methods=["patch"], url_path="status", permission_classes=[role_in(Roles.PLATFORM_ADMIN)])
    def set_status(self, request, pk=None):
        """PATCH /api/organizations/{id}/status {"status": "suspended"} — app owner only."""
        org = self.get_object()
        body = OrganizationStatusSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        org.status = body.validated_data["status"]
        org.save(update_fields=["status", "updated_at"])
        audit(request.user, "organization_status", org, status=org.status)
        return Response(OrganizationSerializer(org, context={"request": request}).data)


@api_view(["GET"])
@permission_classes([role_in(Roles.PLATFORM_ADMIN, Roles.DISTRIBUTOR)])
def distributor_summary(request):
    """Per-operator numbers for distributors. No customer personal data is exposed here."""
    user = request.user
    orgs = Organization.objects.all()
    if user.role == Roles.DISTRIBUTOR:
        orgs = orgs.filter(distributor=user.distributor)
    elif request.query_params.get("distributor"):
        orgs = orgs.filter(distributor_id=request.query_params["distributor"])
    period = month_start(timezone.localdate())
    rows = []
    for org in orgs.order_by("name"):
        bills = Bill.objects.filter(organization=org, period=period).exclude(status=Bill.Status.CANCELLED)
        billed = bills.aggregate(total=Sum("amount_due"))["total"] or 0
        collected = (
            Payment.objects.filter(organization=org, status=Payment.Status.VALID, bill__period=period)
            .aggregate(total=Sum("amount"))["total"] or 0
        )
        customers = Customer.objects.filter(organization=org).aggregate(
            active=Count("id", filter=Q(status=Customer.Status.ACTIVE)),
            cable=Count("id", filter=Q(status=Customer.Status.ACTIVE, plan__category="cable")),
            internet=Count("id", filter=Q(status=Customer.Status.ACTIVE, plan__category="internet")),
        )
        rows.append({
            "organization_id": org.id,
            "name": org.name,
            "code": org.code,
            "status": org.status,
            "active_customers": customers["active"],
            "cable_customers": customers["cable"],
            "internet_customers": customers["internet"],
            "billed_this_month": billed,
            "collected_this_month": collected,
            "collection_percent": round(float(collected) * 100 / float(billed), 1) if billed else 0,
        })
    return Response({"period": period.strftime("%Y-%m"), "operators": rows})



class SignupRequestViewSet(
    mixins.CreateModelMixin, mixins.ListModelMixin, mixins.RetrieveModelMixin,
    mixins.UpdateModelMixin, mixins.DestroyModelMixin, viewsets.GenericViewSet,
):
    """
    POST   /api/signup-requests        public sign-up form (no login, rate limited)
    GET    /api/signup-requests        app owner only (?status=new, ?kind=lco_desk|website)
    PATCH  /api/signup-requests/<id>   app owner: status / notes
    DELETE /api/signup-requests/<id>   app owner
    GET    /api/signup-requests/summary  app owner: {"new": n}
    """

    queryset = SignupRequest.objects.all()
    serializer_class = SignupRequestSerializer

    def get_permissions(self):
        if self.action == "create":
            return [AllowAny()]
        return [role_in(Roles.PLATFORM_ADMIN)()]

    def get_throttles(self):
        if self.action == "create":
            self.throttle_scope = "signup"
            return [ScopedRateThrottle()]
        return []

    def get_queryset(self):
        qs = super().get_queryset()
        wanted = self.request.query_params.get("status")
        if wanted:
            qs = qs.filter(status=wanted)
        kind = self.request.query_params.get("kind")
        if kind:
            qs = qs.filter(kind=kind)
        return qs

    def create(self, request, *args, **kwargs):
        form = PublicSignupSerializer(data=request.data)
        form.is_valid(raise_exception=True)
        data = dict(form.validated_data)
        if data.pop("website", ""):
            # Bot filled the hidden field: pretend it worked, save nothing.
            return Response({"ok": True}, status=status.HTTP_201_CREATED)
        # Same mobile again within 30 days and not handled yet: refresh that row instead of a duplicate.
        recent = (
            SignupRequest.objects.filter(
                mobile=data["mobile"],
                kind=data.get("kind", SignupRequest.Kind.LCO_DESK),
                status__in=[SignupRequest.Status.NEW, SignupRequest.Status.CONTACTED],
                created_at__gte=timezone.now() - timedelta(days=30),
            ).first()
        )
        if recent:
            for field, value in data.items():
                if value not in ("", None):
                    setattr(recent, field, value)
            recent.submit_count += 1
            recent.save()
            signup_notify.notify(recent, again=True)
        else:
            signup_notify.notify(SignupRequest.objects.create(**data))
        # Never echo stored data back to an anonymous caller.
        return Response({"ok": True}, status=status.HTTP_201_CREATED)

    def perform_update(self, serializer):
        before = serializer.instance.status
        obj = serializer.save()
        if obj.status != before:
            audit(self.request.user, "signup_status", obj, before=before, after=obj.status)

    def perform_destroy(self, instance):
        audit(self.request.user, "signup_deleted", instance, business=instance.business_name, mobile=instance.mobile)
        instance.delete()

    @action(detail=False, methods=["get"])
    def summary(self, request):
        new = SignupRequest.objects.filter(status=SignupRequest.Status.NEW)
        return Response({"new": new.count(), "new_lco_desk": new.filter(kind=SignupRequest.Kind.LCO_DESK).count(),
                         "new_website": new.filter(kind=SignupRequest.Kind.WEBSITE).count()})



@api_view(["GET"])
@permission_classes([role_in(Roles.OWNER, Roles.MANAGER)])
def my_plan(request):
    """
    GET /api/my-plan  - everything the operator's "Plan & SMS" settings page shows, in one call:
    subscription, monthly fee, SMS used this month, a live monthly SMS estimate, where to pay, recent payments.
    Works even after the subscription has ended (so the owner can renew).
    """
    org = require_org_member(request.user)
    payments = (PlatformPayment.objects.filter(organization=org).exclude(status=PlatformPayment.Status.CREATED)
                .select_related("created_by")[:20])
    return Response({
        "organization_id": org.id,
        "organization_name": org.name,
        "subscription": {
            "start": org.subscription_start,
            "end": org.subscription_end,
            "state": org.subscription_state(),
            "awaiting_first_payment": org.awaiting_first_payment,
            "days_left": org.days_left(),
            "monthly_fee": str(platform_billing.money(org.monthly_fee)) if org.monthly_fee is not None else None,
            "special_fee": org.monthly_fee is not None,
            "renewal_options": platform_billing.renewal_options(org),
            "plan": plan_summary(org),
        },
        "sms": platform_billing.sms_usage(org),
        "estimate": platform_billing.sms_estimate(org),
        "pay": platform_billing.payment_info(org),
        "payments": PlatformPaymentSerializer(payments, many=True).data,
    })


def _price(org, kind, quantity, plan_customers=None):
    """(rate, amount, plan_customers) from the operator's own rates / plan. Never from the browser:
    the browser may only say WHICH plan (checked against the operator's customers), never the amount."""
    if kind == PlatformPayment.Kind.SMS:
        rate = org.sms_rate
        amount = platform_billing.money(rate * quantity)
        if amount <= 0:
            raise ValidationError({"kind": "Nothing to pay for SMS. Contact LCO Desk."})
        return rate, amount, None
    try:
        amount, plan_customers = platform_billing.renewal_quote(org, quantity, plan_customers=plan_customers)
    except platform_billing.PlanNotAllowed:
        raise ValidationError({"plan_customers": "This plan is smaller than your number of customers. Pick a bigger plan."})
    if amount is None:
        raise ValidationError({"quantity": "Choose 1, 3, 6 or 12 months."})
    if amount <= 0:
        raise ValidationError({"kind": "Nothing to pay for your plan. Contact LCO Desk."})
    # rate = average per month, for the record
    return platform_billing.money(amount / quantity), amount, plan_customers


class PlatformPaymentViewSet(mixins.ListModelMixin, viewsets.GenericViewSet):
    """
    POST /api/platform-payments                 operator (owner/manager): "I paid" (+ optional UTR), amount worked out here
    GET  /api/platform-payments                 operator: own; app owner: all (?status=pending)
    POST /api/platform-payments/<id>/approve    app owner: adds SMS credits / extends the subscription
    POST /api/platform-payments/<id>/reject     app owner: {"note": "..."}
    GET  /api/platform-payments/summary         app owner: {"pending": n}
    POST /api/platform-payments/checkout        operator: {"kind","quantity"} -> Cashfree payment_session_id
    POST /api/platform-payments/verify          operator: {"order_id"} after Cashfree sends them back
    """

    serializer_class = PlatformPaymentSerializer

    def get_permissions(self):
        if self.action in ("approve", "reject", "summary"):
            return [role_in(Roles.PLATFORM_ADMIN)()]
        return [role_in(Roles.PLATFORM_ADMIN, Roles.OWNER, Roles.MANAGER)()]

    def get_queryset(self):
        user = self.request.user
        qs = PlatformPayment.objects.select_related("organization", "created_by")
        if user.role != Roles.PLATFORM_ADMIN:
            qs = qs.filter(organization=require_org_member(user))
        wanted = self.request.query_params.get("status")
        return qs.filter(status=wanted) if wanted else qs

    def create(self, request):
        org = require_org_member(request.user)
        form = PlatformPaymentClaimSerializer(data=request.data)
        form.is_valid(raise_exception=True)
        data = form.validated_data
        rate, amount, plan_customers = _price(org, data["kind"], data["quantity"], data.get("plan_customers"))
        # "Paid" tapped twice by mistake: keep the first one.
        recent = PlatformPayment.objects.filter(
            organization=org, kind=data["kind"], amount=amount, status=PlatformPayment.Status.PENDING,
            created_at__gte=timezone.now() - timedelta(minutes=5),
        ).first()
        if recent:
            return Response(PlatformPaymentSerializer(recent).data, status=status.HTTP_200_OK)
        payment = PlatformPayment.objects.create(
            organization=org, kind=data["kind"], quantity=data["quantity"], rate=rate,
            amount=amount, plan_customers=plan_customers, upi_app=data.get("upi_app", ""),
            utr=data["utr"], created_by=request.user,
        )
        audit(request.user, "platform_payment_claimed", payment, kind=payment.kind, amount=str(payment.amount))
        return Response(PlatformPaymentSerializer(payment).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"])
    def approve(self, request, pk=None):
        payment = self.get_object()
        if payment.status != PlatformPayment.Status.PENDING:
            raise ValidationError({"status": "This payment was already checked."})
        payment = platform_billing.approve_payment(payment, request.user)
        audit(request.user, "platform_payment_approved", payment, kind=payment.kind, amount=str(payment.amount),
              organization=payment.organization.code)
        return Response(PlatformPaymentSerializer(payment).data)

    @action(detail=True, methods=["post"])
    def reject(self, request, pk=None):
        payment = self.get_object()
        if payment.status != PlatformPayment.Status.PENDING:
            raise ValidationError({"status": "This payment was already checked."})
        payment.status = PlatformPayment.Status.REJECTED
        payment.admin_note = str(request.data.get("note", ""))[:300]
        payment.decided_by = request.user
        payment.decided_at = timezone.now()
        payment.save()
        audit(request.user, "platform_payment_rejected", payment, note=payment.admin_note)
        return Response(PlatformPaymentSerializer(payment).data)

    @action(detail=False, methods=["post"])
    def checkout(self, request):
        """POST {"kind", "quantity", "gateway": "cashfree"|"payu"}. Amount is always worked out here."""
        org = require_org_member(request.user)
        gateway = str(request.data.get("gateway") or PlatformPayment.Gateway.CASHFREE)
        modules = {PlatformPayment.Gateway.CASHFREE: cashfree, PlatformPayment.Gateway.PAYU: payu}
        if gateway not in modules or not modules[gateway].enabled(org):
            raise ValidationError({"detail": "Online payment is not available. Pay by UPI QR."})
        form = PlatformPaymentClaimSerializer(data={"kind": request.data.get("kind"),
                                                    "quantity": request.data.get("quantity"),
                                                    "plan_customers": request.data.get("plan_customers")})
        form.is_valid(raise_exception=True)
        kind, quantity = form.validated_data["kind"], form.validated_data["quantity"]
        rate, amount, plan_customers = _price(org, kind, quantity, form.validated_data.get("plan_customers"))
        order_id = f"lcod_{org.id}_{uuid.uuid4().hex[:12]}"
        payment = PlatformPayment.objects.create(
            organization=org, kind=kind, quantity=quantity, rate=rate, amount=amount,
            plan_customers=plan_customers, status=PlatformPayment.Status.CREATED, gateway=gateway,
            gateway_order_id=order_id, created_by=request.user,
        )
        note = (f"Sms payment org_{org.id}" if kind == PlatformPayment.Kind.SMS else f"Renewal Payment org_{org.id}")
        if gateway == PlatformPayment.Gateway.PAYU:
            product = (f"LCO Desk SMS {quantity}" if kind == PlatformPayment.Kind.SMS
                       else f"LCO Desk renewal {quantity} months")
            try:
                form_data = payu.checkout_form(order_id=order_id, amount=amount, org=org, user=request.user,
                                               product=product)
            except payu.PayUError as exc:
                payment.delete()
                raise ValidationError({"detail": f"Could not start online payment. {exc}"})
            audit(request.user, "platform_payment_checkout", payment, kind=kind, amount=str(amount), gateway="payu")
            return Response({"gateway": "payu", "order_id": order_id, "amount": str(amount), **form_data},
                            status=status.HTTP_201_CREATED)
        try:
            order = cashfree.create_order(order_id=order_id, amount=amount, org=org, user=request.user, note=note)
        except cashfree.CashfreeError as exc:
            payment.delete()  # never reached Cashfree: nothing to keep
            raise ValidationError({"detail": f"Could not start online payment. {exc}"})
        audit(request.user, "platform_payment_checkout", payment, kind=kind, amount=str(amount))
        return Response({"gateway": "cashfree", "order_id": order_id,
                         "payment_session_id": order["payment_session_id"], "amount": str(amount)},
                        status=status.HTTP_201_CREATED)

    @action(detail=False, methods=["post"])
    def verify(self, request):
        org = require_org_member(request.user)
        payment = PlatformPayment.objects.filter(
            organization=org, gateway_order_id=str(request.data.get("order_id", ""))[:45]).first()
        if not payment:
            raise ValidationError({"order_id": "Payment not found."})
        try:
            payment = confirm_online(payment)
        except (cashfree.CashfreeError, payu.PayUError) as exc:
            raise ValidationError({"detail": f"Could not check the payment now. {exc}"})
        return Response(PlatformPaymentSerializer(payment).data)

    @action(detail=False, methods=["get"])
    def summary(self, request):
        return Response({"pending": PlatformPayment.objects.filter(status=PlatformPayment.Status.PENDING).count()})


@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def cashfree_webhook(request):
    """
    POST /api/payments/cashfree/webhook  - Cashfree calls this when a payment succeeds / fails.
    Signature checked with the secret key; then we still ask Cashfree for the order before approving.
    """
    raw = request.body
    if not cashfree.verify_webhook(raw, request.headers.get("x-webhook-timestamp", ""),
                                   request.headers.get("x-webhook-signature", "")):
        return Response({"detail": "bad signature"}, status=status.HTTP_400_BAD_REQUEST)
    order_id = str(((request.data.get("data") or {}).get("order") or {}).get("order_id", ""))[:45]
    payment = PlatformPayment.objects.filter(gateway_order_id=order_id).first() if order_id else None
    if payment:
        try:
            cashfree.confirm(payment)
        except cashfree.CashfreeError:
            return Response({"detail": "retry"}, status=status.HTTP_503_SERVICE_UNAVAILABLE)  # Cashfree retries
    return Response({"ok": True})


def confirm_online(payment):
    """Ask the gateway this payment went through (never the browser)."""
    if payment.gateway == PlatformPayment.Gateway.PAYU:
        return payu.confirm(payment)
    if payment.gateway == PlatformPayment.Gateway.CASHFREE:
        return cashfree.confirm(payment)
    return payment


def _payu_payment(posted):
    """The CREATED PayU payment this form is about, only if PayU really signed it."""
    order_id = str(posted.get("txnid", ""))[:45]
    if not payu.ORDER_ID.match(order_id) or not payu.response_hash_ok(posted):
        if order_id:
            log.warning("PayU: bad hash or order id for %s", order_id)
        return None, order_id
    payment = PlatformPayment.objects.filter(gateway=PlatformPayment.Gateway.PAYU, gateway_order_id=order_id).first()
    return payment, order_id


@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
@parser_classes([FormParser, MultiPartParser])
def payu_return(request):
    """
    POST /api/payments/payu/return - PayU sends the operator's browser here (surl / furl) with the result.
    We check the signature, ask PayU ourselves, then send the browser back to Settings > Plan & SMS,
    where the app shows the result. Only our own fixed page, never a URL from the request.
    """
    payment, order_id = _payu_payment(request.data)
    if payment is not None:
        try:
            confirm_online(payment)
        except payu.PayUError:
            pass  # the Plan page checks again with /verify
    back = settings.PAYU_APP_RETURN_URL
    if payu.ORDER_ID.match(order_id or ""):
        back += ("&" if "?" in back else "?") + f"order_id={order_id}"
    return HttpResponseRedirect(back, status=303)


@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
@parser_classes([FormParser, MultiPartParser, ObjectJSONParser])
def payu_webhook(request):
    """POST /api/payments/payu/webhook - PayU's server calls this. Signature checked, then PayU asked again."""
    payment, _ = _payu_payment(request.data)
    if payment is None:
        return Response({"detail": "ignored"}, status=status.HTTP_200_OK)  # never tell callers why
    try:
        confirm_online(payment)
    except payu.PayUError:
        return Response({"detail": "retry"}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
    return Response({"ok": True})


@api_view(["GET"])
@authentication_classes([NoAuth])
@permission_classes([AllowAny])
@throttle_classes([ScopedRateThrottle])
def public_pricing(request):
    """GET /api/pricing - public price list for the pricing page. Read-only, no customer or operator data."""
    from .pricing import public_price_list

    return Response(public_price_list(), headers={"Cache-Control": "public, max-age=300"})


public_pricing.cls.throttle_scope = "public_pricing"

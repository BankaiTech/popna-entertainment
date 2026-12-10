"""Cash with staff, and cash handed over to the office.

Cash moves agent -> manager -> owner. For anyone but the owner:
    cash in hand = valid cash payments they collected + cash handed to them - cash they handed over.
A UPI / card payment the office marked "Not received" counts as cash: the staff member still owes it.
The owner is the end of the chain, so the owner is not listed.
"""
from decimal import Decimal

from django.db import transaction
from django.db.models import Max, Q, Sum
from django.utils import timezone
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action, api_view
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from accounts.models import User
from core.audit import audit
from core.mixins import OrgScopedPKField, require_org
from core.permissions import ReadWriteRoles, Roles, role_in

from .models import CashHandover, Payment

ZERO = Decimal("0")


def _sums(qs, key):
    return {row[key]: row["t"] or ZERO for row in qs.values(key).annotate(t=Sum("amount"))}


def cash_rows(org, only_user=None):
    payments = Payment.objects.filter(
        Q(method=Payment.Method.CASH) | Q(office_check=Payment.OfficeCheck.NOT_RECEIVED),
        organization=org, status=Payment.Status.VALID)
    handovers = CashHandover.objects.filter(organization=org, status=CashHandover.Status.VALID)
    if only_user is not None:
        payments = payments.filter(collected_by=only_user)
        handovers_given = handovers.filter(agent=only_user)
        handovers_got = handovers.filter(received_by=only_user)
    else:
        handovers_given = handovers_got = handovers
    collected = _sums(payments, "collected_by")
    today = _sums(payments.filter(collected_at__date=timezone.localdate()), "collected_by")
    given = _sums(handovers_given, "agent")
    got = _sums(handovers_got, "received_by")
    last = {row["agent"]: row["at"] for row in handovers_given.values("agent").annotate(at=Max("created_at"))}

    users = User.objects.filter(organization=org).exclude(role=Roles.OWNER)
    if only_user is not None:
        users = users.filter(pk=only_user.pk)
    rows = []
    for u in users:
        c, g, r = collected.get(u.id, ZERO), given.get(u.id, ZERO), got.get(u.id, ZERO)
        in_hand = c + r - g
        # People who never touched cash (and are not active field staff) are left out.
        if not (c or g or r) and not (u.is_active and u.role in Roles.FIELD) and only_user is None:
            continue
        rows.append({
            "user_id": u.id, "name": u.display_name, "role": u.role, "is_active": u.is_active,
            "collected": c, "received": r, "handed_over": g, "in_hand": in_hand,
            "today_collected": today.get(u.id, ZERO), "last_handover_at": last.get(u.id),
        })
    rows.sort(key=lambda x: (-x["in_hand"], x["name"].lower()))
    return rows


def in_hand(org, user):
    rows = cash_rows(org, only_user=user)
    return rows[0]["in_hand"] if rows else ZERO


@api_view(["GET"])
def cash_summary(request):
    user = request.user
    org = require_org(user)
    if user.role in Roles.OFFICE:
        rows = cash_rows(org)
        return Response({"rows": rows, "total_in_hand": sum((r["in_hand"] for r in rows), ZERO)})
    if user.role in Roles.FIELD:
        return Response({"rows": cash_rows(org, only_user=user)})
    raise PermissionDenied()


class CashHandoverSerializer(serializers.ModelSerializer):
    agent_id = OrgScopedPKField(source="agent", queryset=User.objects.exclude(role=Roles.OWNER))
    agent_name = serializers.CharField(source="agent.display_name", read_only=True)
    received_by_name = serializers.CharField(source="received_by.display_name", read_only=True)
    amount = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=Decimal("1"))

    class Meta:
        model = CashHandover
        fields = ["id", "agent_id", "agent_name", "amount", "received_by", "received_by_name", "note", "status",
                  "cancel_reason", "cancelled_at", "created_at"]
        read_only_fields = ["received_by", "status", "cancel_reason", "cancelled_at", "created_at"]


class CancelHandoverSerializer(serializers.Serializer):
    reason = serializers.CharField(min_length=3, max_length=200)


class CashHandoverViewSet(mixins.CreateModelMixin, mixins.ListModelMixin, viewsets.GenericViewSet):
    """Owner / manager records cash received from a staff member. Field staff see only their own."""

    serializer_class = CashHandoverSerializer
    permission_classes = [ReadWriteRoles]
    read_roles = (Roles.OWNER, Roles.MANAGER, Roles.AGENT, Roles.TECHNICIAN)
    write_roles = (Roles.OWNER, Roles.MANAGER)
    filterset_fields = {"agent": ["exact"], "status": ["exact"]}

    def get_queryset(self):
        user = self.request.user
        org = require_org(user)
        qs = CashHandover.objects.filter(organization=org).select_related("agent", "received_by")
        if user.role in Roles.FIELD:
            qs = qs.filter(agent=user)
        return qs

    def create(self, request, *args, **kwargs):
        s = self.get_serializer(data=request.data)
        s.is_valid(raise_exception=True)
        org = require_org(request.user)
        agent = s.validated_data["agent"]
        amount = s.validated_data["amount"]
        if agent.pk == request.user.pk:
            raise ValidationError({"agent_id": "You cannot receive cash from yourself."})
        with transaction.atomic():
            # Lock this person, so two "Received" taps at once cannot take more than they hold.
            User.objects.select_for_update().get(pk=agent.pk)
            holding = in_hand(org, agent)
            if amount > holding:
                raise ValidationError({"amount": f"More than the cash with this person (Rs.{holding})."})
            h = CashHandover.objects.create(organization=org, agent=agent, amount=amount, received_by=request.user,
                                            note=s.validated_data.get("note", ""))
        audit(request.user, "cash_received", h, agent=agent.username, amount=amount)
        return Response(self.get_serializer(h).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"], permission_classes=[role_in(Roles.OWNER)])
    def cancel(self, request, pk=None):
        body = CancelHandoverSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        with transaction.atomic():
            h = CashHandover.objects.select_for_update().get(pk=self.get_object().pk)
            if h.status == CashHandover.Status.CANCELLED:
                raise ValidationError({"detail": "Already cancelled."})
            h.status = CashHandover.Status.CANCELLED
            h.cancelled_by = request.user
            h.cancelled_at = timezone.now()
            h.cancel_reason = body.validated_data["reason"]
            h.save(update_fields=["status", "cancelled_by", "cancelled_at", "cancel_reason", "updated_at"])
        audit(request.user, "cash_handover_cancelled", h, reason=h.cancel_reason)
        return Response(self.get_serializer(h).data)

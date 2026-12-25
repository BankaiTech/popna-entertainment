"""
What happens to one serial-numbered modem / ONU / router / set-top box after it is bought.

    POST /api/stock-units/<id>/move   {"action": ..., "customer_id"?, "staff_id"?, "condition"?, "note"?}
    GET  /api/stock-units/<id>/history

Actions (office = owner / manager; field = agent / technician):
    to_staff        office: in stock → with an agent / technician (to install)
    back_to_stock   office or the holder: with staff → in stock;  office: faulty → in stock (repaired)
    issue           give FREE / ON RENT to a customer (still ours). Office: from stock or staff; field: only
                    pieces they hold. Fills the customer's box / ONU number when it is empty.
    take_back       from a customer, condition good | faulty. Good → in stock (field: stays with them).
    faulty          office: in stock / with staff → faulty
    return_supplier office: in stock / faulty → returned to supplier
Selling stays in Sales (status sold). Stock on hand counts pieces in stock + with staff; issued, sold, faulty
and returned pieces are not on hand, and every change here writes the matching stock movement.
"""
from django.db import transaction
from rest_framework.exceptions import PermissionDenied, ValidationError

from core.audit import audit
from core.permissions import Roles

from .models import StockMovement, StockUnit, StockUnitEvent

S = StockUnit.Status
ON_HAND = (S.IN_STOCK, S.WITH_STAFF)
ACTIONS = ("to_staff", "back_to_stock", "issue", "take_back", "faulty", "return_supplier")


def _movement(unit, qty, kind, user, note):
    StockMovement.objects.create(organization=unit.organization, item=unit.item, quantity=qty, kind=kind,
                                 note=f"{unit.serial}: {note}"[:200], created_by=user)


@transaction.atomic
def move(unit, user, action, *, customer=None, staff=None, condition="good", note=""):
    unit = StockUnit.objects.select_for_update().select_related("item").get(pk=unit.pk)
    office = user.role in Roles.OFFICE
    holder = unit.held_by_id == user.id
    note = (note or "").strip()[:200]
    was = unit.status
    if action not in ACTIONS:
        raise ValidationError({"action": "Unknown action."})
    if not office and action not in ("issue", "take_back", "back_to_stock"):
        raise PermissionDenied("Only the owner or manager can do this.")

    if action == "to_staff":
        if staff is None or staff.role not in Roles.FIELD or not staff.is_active:
            raise ValidationError({"staff_id": "Choose an active agent or technician."})
        if was not in ON_HAND:
            raise ValidationError({"action": "Only a piece in stock can be given to staff."})
        unit.status, unit.held_by = S.WITH_STAFF, staff
        kind = StockUnitEvent.Kind.TO_STAFF

    elif action == "back_to_stock":
        if was == S.WITH_STAFF and (office or holder):
            pass
        elif was == S.FAULTY and office:
            _movement(unit, 1, StockMovement.Kind.ADJUST, user, "repaired, back in stock")
        else:
            raise ValidationError({"action": "This piece can't be put back in stock now."})
        unit.status, unit.held_by = S.IN_STOCK, None
        kind = StockUnitEvent.Kind.BACK_TO_STOCK

    elif action == "issue":
        if customer is None:
            raise ValidationError({"customer_id": "Choose the customer."})
        if customer.organization_id != unit.organization_id:
            raise ValidationError({"customer_id": "Choose the customer."})
        if not (was == S.IN_STOCK and office) and not (was == S.WITH_STAFF and (office or holder)):
            raise ValidationError({"action": "This piece is not available. "
                                             + ("Take it from your office first." if not office else "")})
        _movement(unit, -1, StockMovement.Kind.ISSUE, user, f"given to {customer.name}")
        unit.status, unit.customer, unit.held_by = S.ISSUED, customer, None
        if not customer.stb_number and unit.item.category in ("stb", "onu"):
            customer.stb_number = unit.serial[:50]
            customer.save(update_fields=["stb_number", "updated_at"])
        kind = StockUnitEvent.Kind.ISSUED

    elif action == "take_back":
        if was != S.ISSUED:
            raise ValidationError({"action": "Only a piece given to a customer (free / rent) can be taken back."})
        customer = unit.customer
        if condition == "faulty":
            unit.status, unit.held_by = S.FAULTY, None
            kind = StockUnitEvent.Kind.TAKEN_BACK_FAULTY
        elif condition == "good":
            _movement(unit, 1, StockMovement.Kind.TAKE_BACK, user, "taken back")
            unit.status, unit.held_by = (S.IN_STOCK, None) if office else (S.WITH_STAFF, user)
            kind = StockUnitEvent.Kind.TAKEN_BACK
        else:
            raise ValidationError({"condition": "Say if it is good or faulty."})
        unit.customer = None

    elif action == "faulty":
        if was not in ON_HAND:
            raise ValidationError({"action": "Only a piece in stock or with staff can be marked faulty."})
        _movement(unit, -1, StockMovement.Kind.ADJUST, user, "faulty")
        unit.status, unit.held_by = S.FAULTY, None
        kind = StockUnitEvent.Kind.FAULTY

    else:  # return_supplier
        if was not in (S.IN_STOCK, S.FAULTY):
            raise ValidationError({"action": "Only a piece in stock or faulty can go back to the supplier."})
        if was == S.IN_STOCK:
            _movement(unit, -1, StockMovement.Kind.ADJUST, user, "returned to supplier")
        unit.status, unit.held_by = S.RETURNED, None
        kind = StockUnitEvent.Kind.RETURNED

    unit.save(update_fields=["status", "customer", "held_by", "updated_at"])
    StockUnitEvent.objects.create(organization=unit.organization, unit=unit, kind=kind, customer=customer,
                                  staff=staff if action == "to_staff" else None, by=user, note=note)
    audit(user, f"stock_unit_{action}", unit, serial=unit.serial, before=was, after=unit.status)
    return unit

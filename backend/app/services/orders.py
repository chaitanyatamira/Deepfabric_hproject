"""Customer orders: state machine and edits (RULES 7).

Concurrency: every write goes through _lock_order(), which locks all the
order's SKUs (plus any SKU the edit is about to add), then the order row, then
re-checks that the SKU set didn't change in between. Edits require the order's
`version` (optimistic locking). State transitions to a state the order is
already in are idempotent no-ops.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import Customer, LocationRow, Order, OrderLine, Shipment, Sku
from app.db.timeutil import to_db

from . import audit, inventory, planning
from .context import RequestContext
from .errors import Conflict, NotFound, ValidationFailed, check_version
from .locking import assert_covered, lock_skus

PRIORITIES = ("LOW", "MED", "HIGH")
EDITABLE = ("DRAFT", "CONFIRMED", "FULFILLING")
PLANNED = ("CONFIRMED", "FULFILLING")


class _Unset:
    def __repr__(self) -> str:
        return "UNSET"


UNSET: Any = _Unset()


@dataclass(frozen=True)
class NewLine:
    sku_id: int
    qty: int
    preferred_location_id: int | None = None


@dataclass
class LockedOrder:
    order: Order
    lines: list[OrderLine]
    sku_ids: set[int]

    @property
    def active_lines(self) -> list[OrderLine]:
        return [ln for ln in self.lines if ln.deleted_at is None]

    def line(self, line_id: int) -> OrderLine:
        for ln in self.lines:
            if ln.id == line_id:
                return ln
        raise NotFound(f"line {line_id} not found on order {self.order.order_number}")


def order_dict(o: Order) -> dict[str, Any]:
    return {
        "order_number": o.order_number,
        "status": o.status,
        "priority": o.priority,
        "customer_name": o.customer_name,
        "requested_ship_date": o.requested_ship_date,
        "preferred_location_id": o.preferred_location_id,
        "version": o.version,
    }


def line_dict(ln: OrderLine) -> dict[str, Any]:
    return {
        "line_no": ln.line_no,
        "sku_id": ln.sku_id,
        "qty": ln.qty,
        "preferred_location_id": ln.preferred_location_id,
        "released_qty": ln.released_qty,
        "shipped_qty": ln.shipped_qty,
        "canceled_qty": ln.canceled_qty,
        "deleted": ln.deleted_at is not None,
    }


# --------------------------------------------------------------------------- helpers


def _lock_order(session: Session, order_id: int, extra_skus: set[int] = frozenset()) -> LockedOrder:
    if session.scalar(select(Order.id).where(Order.id == order_id)) is None:
        raise NotFound(f"order {order_id} not found")
    skus = _active_skus(session, order_id) | set(extra_skus)
    lock_skus(session, skus)
    order = session.execute(
        select(Order).where(Order.id == order_id).with_for_update().execution_options(populate_existing=True)
    ).scalar_one()
    assert_covered(session, _active_skus(session, order_id))  # a line was added between our read and the lock
    lines = list(
        session.scalars(
            select(OrderLine)
            .where(OrderLine.order_id == order_id)
            .order_by(OrderLine.line_no)
            .execution_options(populate_existing=True)
        )
    )
    return LockedOrder(order, lines, skus)


lock_order = _lock_order


def _active_skus(session: Session, order_id: int) -> set[int]:
    return set(
        session.scalars(select(OrderLine.sku_id).where(OrderLine.order_id == order_id, OrderLine.deleted_at.is_(None)))
    )


def _require_editable(o: Order) -> None:
    if o.status not in EDITABLE:
        raise Conflict(f"order {o.order_number} is {o.status} and can no longer be changed", code="invalid_state")


def _check_location(session: Session, location_id: int | None) -> None:
    if location_id is not None and session.get(LocationRow, location_id) is None:
        raise ValidationFailed(f"unknown location_id {location_id}")


def _check_sku(session: Session, sku_id: int) -> None:
    if session.get(Sku, sku_id) is None:
        raise ValidationFailed(f"unknown sku_id {sku_id}")


def _replan(session: Session, ctx: RequestContext, lo: LockedOrder) -> None:
    if lo.order.status in PLANNED or lo.order.status in ("SHIPPED", "CANCELED"):
        planning.recompute_skus(session, ctx, lo.sku_ids)


def _maybe_complete(ctx: RequestContext, lo: LockedOrder) -> None:
    """FULFILLING -> SHIPPED once every line is shipped or canceled."""
    o = lo.order
    if o.status == "FULFILLING" and all(ln.is_closed for ln in lo.lines):
        o.status = "SHIPPED"
        o.closed_at = to_db(ctx.now)


def _bump(o: Order) -> None:
    o.version += 1


# --------------------------------------------------------------------------- create / delete


def create_order(
    session: Session,
    ctx: RequestContext,
    *,
    order_number: str,
    customer_name: str,
    lines: list[NewLine],
    priority: str = "MED",
    requested_ship_date: date | None = None,
    preferred_location_id: int | None = None,
    customer_id: int | None = None,
) -> Order:
    """Creates a DRAFT. Drafts don't take part in allocation, so no SKU locks are needed."""
    errors: list[str] = []
    if not order_number or not order_number.strip():
        errors.append("order_number is required")
    if not customer_name or not customer_name.strip():
        errors.append("customer_name is required")
    if priority not in PRIORITIES:
        errors.append(f"priority must be one of {PRIORITIES}")
    if customer_id is not None and session.get(Customer, customer_id) is None:
        errors.append(f"unknown customer_id {customer_id}")
    if preferred_location_id is not None and session.get(LocationRow, preferred_location_id) is None:
        errors.append(f"unknown preferred_location_id {preferred_location_id}")
    seen: set[int] = set()
    for i, nl in enumerate(lines):
        if nl.qty is None or nl.qty <= 0:
            errors.append(f"line {i + 1}: qty must be > 0")
        if session.get(Sku, nl.sku_id) is None:
            errors.append(f"line {i + 1}: unknown sku_id {nl.sku_id}")
        if nl.preferred_location_id is not None and session.get(LocationRow, nl.preferred_location_id) is None:
            errors.append(f"line {i + 1}: unknown preferred_location_id {nl.preferred_location_id}")
        if nl.sku_id in seen:
            errors.append(f"line {i + 1}: sku_id {nl.sku_id} appears twice; use one line")  # EC-O10
        seen.add(nl.sku_id)
    if errors:
        raise ValidationFailed("invalid order", details={"errors": errors})
    number = order_number.strip()
    if session.scalar(select(Order.id).where(Order.order_number == number)) is not None:
        raise Conflict(f"order_number {number} already exists", code="duplicate_order_number")  # EC-O01

    o = Order(
        order_number=number, customer_id=customer_id, customer_name=customer_name.strip(), priority=priority,
        status="DRAFT", requested_ship_date=requested_ship_date, preferred_location_id=preferred_location_id,
        version=1, created_by=ctx.actor_id,
    )
    session.add(o)
    try:
        session.flush()
    except IntegrityError as exc:
        raise Conflict(f"order_number {number} already exists", code="duplicate_order_number") from exc
    for i, nl in enumerate(lines, start=1):
        session.add(OrderLine(order_id=o.id, line_no=i, sku_id=nl.sku_id, qty=nl.qty,
                              preferred_location_id=nl.preferred_location_id, version=1))
    session.flush()
    audit.record(session, ctx, action="ORDER_CREATED", entity_type="order", entity_id=o.id, order_id=o.id,
                 after={**order_dict(o), "lines": [nl.__dict__ for nl in lines]})
    return o


def delete_draft_order(session: Session, ctx: RequestContext, order_id: int, *, expected_version: int) -> None:
    lo = _lock_order(session, order_id)
    if lo.order.status != "DRAFT":
        raise Conflict("only DRAFT orders can be deleted; cancel instead", code="invalid_state")
    check_version("order", order_id, expected_version, lo.order.version)
    audit.record(session, ctx, action="ORDER_DELETED", entity_type="order", entity_id=order_id, order_id=order_id,
                 before={**order_dict(lo.order), "lines": [line_dict(ln) for ln in lo.lines]})
    session.execute(delete(Order).where(Order.id == order_id))


@dataclass(frozen=True)
class NewOrder:
    order_number: str
    customer_name: str
    lines: list[NewLine]
    priority: str = "MED"
    requested_ship_date: date | None = None
    preferred_location_id: int | None = None
    customer_id: int | None = None
    confirm: bool = False


def bulk_create_orders(session: Session, ctx: RequestContext, specs: list[NewOrder]) -> list[Order]:
    """All or nothing (EC-O19). Locks every SKU involved up front (ascending), then replans each SKU once."""
    if not specs:
        raise ValidationFailed("no orders given")
    numbers = [sp.order_number.strip() for sp in specs if sp.order_number]
    dupes = {n for n in numbers if numbers.count(n) > 1}
    if dupes:
        raise ValidationFailed("order numbers repeat within the request", details={"order_numbers": sorted(dupes)})
    lock_skus(session, {ln.sku_id for sp in specs for ln in sp.lines if session.get(Sku, ln.sku_id)})
    created: list[Order] = []
    row_errors: dict[int, Any] = {}
    for idx, sp in enumerate(specs):
        try:
            with session.begin_nested():
                o = create_order(session, ctx, order_number=sp.order_number, customer_name=sp.customer_name,
                                 lines=sp.lines, priority=sp.priority, requested_ship_date=sp.requested_ship_date,
                                 preferred_location_id=sp.preferred_location_id, customer_id=sp.customer_id)
                if sp.confirm:
                    confirm_order(session, ctx, o.id, replan=False)
                created.append(o)
        except (ValidationFailed, Conflict) as exc:
            row_errors[idx] = {"code": exc.code, "message": exc.message, "details": exc.details}
    if row_errors:
        raise ValidationFailed("invalid orders", details={"rows": row_errors})
    planning.recompute_skus(session, ctx, {ln.sku_id for sp in specs if sp.confirm for ln in sp.lines})
    return created


# --------------------------------------------------------------------------- transitions


def confirm_order(
    session: Session, ctx: RequestContext, order_id: int, *, expected_version: int | None = None, replan: bool = True
) -> Order:
    lo = _lock_order(session, order_id)
    o = lo.order
    if o.status in PLANNED:
        return o  # EC-O03: idempotent, confirmed_at unchanged
    if o.status != "DRAFT":
        raise Conflict(f"order {o.order_number} is {o.status}", code="invalid_state")
    check_version("order", o.id, expected_version, o.version)
    if not lo.active_lines:
        raise ValidationFailed("an order needs at least one line to be confirmed")  # EC-O02
    before = order_dict(o)
    o.status = "CONFIRMED"
    o.confirmed_at = to_db(ctx.now)
    _bump(o)
    audit.record(session, ctx, action="ORDER_CONFIRMED", entity_type="order", entity_id=o.id, order_id=o.id,
                 before=before, after=order_dict(o))
    if replan:
        _replan(session, ctx, lo)
    return o


def cancel_order(
    session: Session, ctx: RequestContext, order_id: int, *, reason: str, expected_version: int | None = None
) -> Order:
    lo = _lock_order(session, order_id)
    o = lo.order
    if o.status == "CANCELED":
        return o
    if o.status == "SHIPPED":
        raise Conflict(f"order {o.order_number} is already shipped", code="invalid_state")  # EC-O18
    check_version("order", o.id, expected_version, o.version)
    if not reason or not reason.strip():
        raise ValidationFailed("reason is required to cancel an order")

    before = order_dict(o)
    lines = {ln.id: ln for ln in lo.lines}
    released = session.scalars(
        select(Shipment).where(Shipment.order_id == o.id, Shipment.status == "RELEASED").with_for_update()
    ).all()
    for sh in released:  # EC-O12: give released units back
        bal = inventory.lock_balance(session, sh.sku_id, sh.location_id)
        bal.hard_reserved -= sh.qty
        bal.version += 1
        lines[sh.order_line_id].released_qty -= sh.qty
        sh.status = "CANCELED"
        sh.canceled_at = to_db(ctx.now)
        sh.reason = reason
        sh.version += 1
    for ln in lo.lines:
        ln.canceled_qty = ln.qty - ln.shipped_qty
        ln.version += 1

    shipped_any = any(ln.shipped_qty > 0 for ln in lo.lines)
    o.status = "SHIPPED" if shipped_any else "CANCELED"  # EC-O13
    o.closed_at = to_db(ctx.now)
    o.cancel_reason = reason
    _bump(o)
    audit.record(session, ctx, action="ORDER_CANCELED", entity_type="order", entity_id=o.id, order_id=o.id,
                 before=before, after={**order_dict(o), "released_shipments_canceled": [s.id for s in released]},
                 reason=reason)
    _replan(session, ctx, lo)
    return o


# --------------------------------------------------------------------------- edits


def update_order(
    session: Session,
    ctx: RequestContext,
    order_id: int,
    *,
    expected_version: int,
    customer_name: str = UNSET,
    priority: str = UNSET,
    requested_ship_date: date | None = UNSET,
    preferred_location_id: int | None = UNSET,
) -> Order:
    lo = _lock_order(session, order_id)
    o = lo.order
    _require_editable(o)
    check_version("order", o.id, expected_version, o.version)
    before = order_dict(o)
    if customer_name is not UNSET:
        if not customer_name or not customer_name.strip():
            raise ValidationFailed("customer_name is required")
        o.customer_name = customer_name.strip()
    if priority is not UNSET:
        if priority not in PRIORITIES:
            raise ValidationFailed(f"priority must be one of {PRIORITIES}")
        o.priority = priority  # EC-O17: re-ranked on this recompute; confirmed_at unchanged
    if requested_ship_date is not UNSET:
        o.requested_ship_date = requested_ship_date
    if preferred_location_id is not UNSET:
        _check_location(session, preferred_location_id)
        o.preferred_location_id = preferred_location_id
    _bump(o)
    audit.record(session, ctx, action="ORDER_UPDATED", entity_type="order", entity_id=o.id, order_id=o.id,
                 before=before, after=order_dict(o))
    _replan(session, ctx, lo)
    return o


def add_line(session: Session, ctx: RequestContext, order_id: int, *, expected_version: int, line: NewLine) -> OrderLine:
    _check_sku(session, line.sku_id)
    _check_location(session, line.preferred_location_id)
    if line.qty is None or line.qty <= 0:
        raise ValidationFailed("qty must be > 0")
    lo = _lock_order(session, order_id, extra_skus={line.sku_id})
    o = lo.order
    _require_editable(o)
    check_version("order", o.id, expected_version, o.version)
    if any(ln.sku_id == line.sku_id for ln in lo.active_lines):
        raise ValidationFailed(f"sku_id {line.sku_id} is already on this order; change that line's qty")  # EC-O10
    next_no = max((ln.line_no for ln in lo.lines), default=0) + 1
    new = OrderLine(order_id=o.id, line_no=next_no, sku_id=line.sku_id, qty=line.qty,
                    preferred_location_id=line.preferred_location_id, version=1)
    session.add(new)
    session.flush()
    lo.lines.append(new)
    _bump(o)
    audit.record(session, ctx, action="ORDER_LINE_ADDED", entity_type="order_line", entity_id=new.id, order_id=o.id,
                 sku_id=new.sku_id, after=line_dict(new))
    _replan(session, ctx, lo)
    return new


def update_line(
    session: Session,
    ctx: RequestContext,
    order_id: int,
    line_id: int,
    *,
    expected_version: int,
    qty: int = UNSET,
    preferred_location_id: int | None = UNSET,
) -> OrderLine:
    lo = _lock_order(session, order_id)
    o = lo.order
    _require_editable(o)
    check_version("order", o.id, expected_version, o.version)
    ln = lo.line(line_id)
    if ln.deleted_at is not None:
        raise NotFound(f"line {line_id} was deleted")
    before = line_dict(ln)
    if qty is not UNSET:
        if qty is None or qty <= 0:
            raise ValidationFailed("qty must be > 0; delete the line instead")  # EC-O07
        floor = ln.released_qty + ln.shipped_qty + ln.canceled_qty
        if qty < floor:
            raise ValidationFailed(  # EC-O06
                f"qty cannot go below {floor} (released {ln.released_qty}, shipped {ln.shipped_qty})"
            )
        ln.qty = qty  # EC-O05: the line keeps its rank
    if preferred_location_id is not UNSET:
        _check_location(session, preferred_location_id)
        ln.preferred_location_id = preferred_location_id
    ln.version += 1
    _maybe_complete(ctx, lo)
    _bump(o)
    audit.record(session, ctx, action="ORDER_LINE_UPDATED", entity_type="order_line", entity_id=ln.id,
                 order_id=o.id, sku_id=ln.sku_id, before=before, after=line_dict(ln))
    _replan(session, ctx, lo)
    return ln


def delete_line(session: Session, ctx: RequestContext, order_id: int, line_id: int, *, expected_version: int) -> None:
    lo = _lock_order(session, order_id)
    o = lo.order
    _require_editable(o)
    check_version("order", o.id, expected_version, o.version)
    ln = lo.line(line_id)
    if ln.deleted_at is not None:
        return
    before = line_dict(ln)
    if o.status == "DRAFT":
        session.delete(ln)  # never allocated, so there is no history to keep
        lo.lines.remove(ln)
    else:
        if len(lo.active_lines) == 1:
            raise ValidationFailed("cannot delete the last line; cancel the order instead")  # EC-O08
        if ln.released_qty or ln.shipped_qty:
            raise ValidationFailed("cannot delete a line with released or shipped units")  # EC-O09
        ln.deleted_at = to_db(ctx.now)  # soft delete keeps pegs history, exceptions, audit
        ln.canceled_qty = ln.qty
        ln.version += 1
        _maybe_complete(ctx, lo)
    _bump(o)
    audit.record(session, ctx, action="ORDER_LINE_DELETED", entity_type="order_line", entity_id=line_id,
                 order_id=o.id, sku_id=before["sku_id"], before=before)
    _replan(session, ctx, lo)


# --------------------------------------------------------------------------- fulfillment


def release_line(
    session: Session,
    ctx: RequestContext,
    order_id: int,
    line_id: int,
    *,
    qty: int,
    reason: str | None = None,
    expected_version: int | None = None,
) -> Shipment:
    """Release on-hand units to the warehouse: a hard reservation (RULES 7.2). Releasing part of a line is a split shipment (8.4)."""
    lo = _lock_order(session, order_id)
    o = lo.order
    if o.status not in PLANNED:
        raise Conflict(f"order {o.order_number} is {o.status}; only confirmed orders can be released", code="invalid_state")
    check_version("order", o.id, expected_version, o.version)
    ln = lo.line(line_id)
    if ln.deleted_at is not None:
        raise NotFound(f"line {line_id} was deleted")
    if qty is None or qty <= 0:
        raise ValidationFailed("qty must be > 0")
    if qty > ln.allocated_qty or ln.planned_location_id is None:
        raise ValidationFailed(  # EC-O15 / EC-P09
            f"only {ln.allocated_qty} units are allocated from on-hand and can be released now",
            details={"allocated_qty": ln.allocated_qty},
        )
    bal = inventory.lock_balance(session, ln.sku_id, ln.planned_location_id)
    if bal.on_hand - bal.hard_reserved < qty:  # defensive: the plan says it's free
        raise Conflict("on-hand changed; retry", code="concurrent_change")
    bal.hard_reserved += qty
    bal.version += 1
    ln.released_qty += qty
    ln.version += 1
    sh = Shipment(order_id=o.id, order_line_id=ln.id, sku_id=ln.sku_id, location_id=ln.planned_location_id,
                  qty=qty, status="RELEASED", released_at=to_db(ctx.now), reason=reason, version=1,
                  created_by=ctx.actor_id)
    session.add(sh)
    if o.status == "CONFIRMED":
        o.status = "FULFILLING"
    _bump(o)
    session.flush()
    audit.record(session, ctx, action="SHIPMENT_RELEASED", entity_type="shipment", entity_id=sh.id, order_id=o.id,
                 sku_id=ln.sku_id, location_id=sh.location_id, reason=reason,
                 after={"qty": qty, "line_id": ln.id, "remaining_open": ln.qty - ln.released_qty - ln.shipped_qty})
    _replan(session, ctx, lo)
    return sh


@dataclass(frozen=True)
class ShipResult:
    shipment: Shipment
    already_shipped: bool


def ship_shipment(session: Session, ctx: RequestContext, shipment_id: int) -> ShipResult:
    """Idempotent (EC-O14): the shipment row lock plus uq_ledger_source make shipping twice a no-op."""
    order_id = session.scalar(select(Shipment.order_id).where(Shipment.id == shipment_id))
    if order_id is None:
        raise NotFound(f"shipment {shipment_id} not found")
    lo = _lock_order(session, order_id)
    sh = session.execute(
        select(Shipment).where(Shipment.id == shipment_id).with_for_update().execution_options(populate_existing=True)
    ).scalar_one()
    if sh.status == "SHIPPED":
        return ShipResult(sh, already_shipped=True)
    if sh.status == "CANCELED":
        raise Conflict(f"shipment {shipment_id} was canceled", code="invalid_state")

    ln = lo.line(sh.order_line_id)
    bal = inventory.lock_balance(session, sh.sku_id, sh.location_id)
    bal.hard_reserved -= sh.qty  # before the on-hand decrement: CHECK hard_reserved <= on_hand
    inventory.apply_ledger(session, ctx, bal, delta=-sh.qty, source_type="SHIPMENT", source_id=sh.id)
    ln.released_qty -= sh.qty
    ln.shipped_qty += sh.qty
    ln.version += 1
    sh.status = "SHIPPED"
    sh.shipped_at = to_db(ctx.now)
    sh.version += 1
    _maybe_complete(ctx, lo)
    _bump(lo.order)
    audit.record(session, ctx, action="SHIPMENT_SHIPPED", entity_type="shipment", entity_id=sh.id,
                 order_id=lo.order.id, sku_id=sh.sku_id, location_id=sh.location_id,
                 after={"qty": sh.qty, "order_status": lo.order.status})
    _replan(session, ctx, lo)
    return ShipResult(sh, already_shipped=False)


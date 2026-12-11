"""Recompute: the bridge between the pure engine and the database (RULES 4.8).

    lock SKU (caller) -> load snapshot -> allocate() -> diff -> write diff
                      -> sync exceptions -> refresh order summaries

If nothing changed, the diff is empty and no plan rows are written. Exceptions
are still re-evaluated, because time-based conditions (overdue receipts) and
header-only edits (requested date, override) change them without changing the plan.
"""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from app.db.models import Allocation, Customer, InventoryBalance, LocationRow, Order, OrderLine, Receipt, Sku
from app.db.timeutil import from_db, to_db
from app.engine import (
    DemandLine,
    Location,
    OnHandSupply,
    PlanDiff,
    Priority,
    PromiseBasis,
    ReceiptSupply,
    SkuPlan,
    SkuSnapshot,
    SourceType,
    StoredLinePlan,
    StoredPeg,
    allocate,
    diff_plan,
)

from . import audit, exceptions
from .context import RequestContext
from .locking import require_locked

PLANNED_ORDER_STATUSES = ("CONFIRMED", "FULFILLING")
OPEN_RECEIPT_STATUSES = ("PLANNED", "IN_TRANSIT")


@dataclass(frozen=True)
class RecomputeResult:
    sku_id: int
    plan: SkuPlan
    diff: PlanDiff
    plan_version: int
    exception_changes: int


def recompute_skus(session: Session, ctx: RequestContext, sku_ids: Iterable[int]) -> dict[int, RecomputeResult]:
    return {sku_id: recompute_sku(session, ctx, sku_id) for sku_id in sorted(set(sku_ids))}


def recompute_sku(session: Session, ctx: RequestContext, sku_id: int) -> RecomputeResult:
    require_locked(session, sku_id)
    session.flush()
    sku = session.get(Sku, sku_id)
    locations = load_locations(session)

    snapshot, receipts_by_id, demand_rows = _load_snapshot(session, sku, locations)
    plan = allocate(snapshot, locations, ctx.now, ctx.settings.engine_config)

    stored_line_rows = session.scalars(
        select(OrderLine)
        .where(OrderLine.sku_id == sku_id, OrderLine.plan_version.is_not(None))
        .execution_options(populate_existing=True)
    ).all()
    stored_pegs = session.scalars(select(Allocation).where(Allocation.sku_id == sku_id)).all()
    diff = diff_plan(
        [_stored_line(r) for r in stored_line_rows],
        [_stored_peg(a) for a in stored_pegs],
        plan,
    )

    lines_by_id: dict[int, OrderLine] = {r.id: r for r in stored_line_rows}
    lines_by_id.update({line.id: line for line, _order in demand_rows.values()})

    if not diff.is_empty:
        sku.plan_version += 1
        sku.planned_at = to_db(ctx.now)
        _apply(session, ctx, sku, diff, lines_by_id)

    changes = exceptions.sync_for_sku(
        session,
        ctx,
        sku=sku,
        plan=plan,
        diff=diff,
        snapshot=snapshot,
        demand_rows=demand_rows,
        lines_by_id=lines_by_id,
        receipts_by_id=receipts_by_id,
        locations=locations,
    )

    touched_orders = {r.order_id for r in lines_by_id.values()} | changes.order_ids
    refresh_order_summaries(session, touched_orders)
    return RecomputeResult(sku_id, plan, diff, sku.plan_version, changes.count)


# --------------------------------------------------------------------------- loading


def load_locations(session: Session) -> dict[int, Location]:
    return {
        r.id: Location(r.id, r.code, r.timezone, r.handling_days, bool(r.is_active))
        for r in session.scalars(select(LocationRow))
    }


def _load_snapshot(
    session: Session, sku: Sku, locations: dict[int, Location]
) -> tuple[SkuSnapshot, dict[int, Receipt], dict[int, tuple[OrderLine, Order]]]:
    balances = session.scalars(
        select(InventoryBalance)
        .where(InventoryBalance.sku_id == sku.id)
        .execution_options(populate_existing=True)
    ).all()
    receipts = session.scalars(
        select(Receipt)
        .where(Receipt.sku_id == sku.id, Receipt.status.in_(OPEN_RECEIPT_STATUSES))
        .execution_options(populate_existing=True)
    ).all()
    rows = session.execute(
        select(OrderLine, Order, Customer.preferred_location_id)
        .join(Order, Order.id == OrderLine.order_id)
        .outerjoin(Customer, Customer.id == Order.customer_id)
        .where(
            OrderLine.sku_id == sku.id,
            OrderLine.deleted_at.is_(None),
            OrderLine.open_qty > 0,
            Order.status.in_(PLANNED_ORDER_STATUSES),
        )
        .execution_options(populate_existing=True)
    ).all()

    demand: list[DemandLine] = []
    demand_rows: dict[int, tuple[OrderLine, Order]] = {}
    for line, order, customer_pref in rows:
        demand_rows[line.id] = (line, order)
        demand.append(
            DemandLine(
                line_id=line.id,
                order_id=order.id,
                order_number=order.order_number,
                line_no=line.line_no,
                priority=Priority[order.priority],
                confirmed_at=from_db(order.confirmed_at),
                open_qty=line.open_qty,
                line_preferred_location_id=line.preferred_location_id,
                order_preferred_location_id=order.preferred_location_id,
                customer_preferred_location_id=customer_pref,
            )
        )

    snapshot = SkuSnapshot(
        sku_id=sku.id,
        sku_code=sku.sku_code,
        lead_time_days=sku.lead_time_days,
        on_hand=tuple(OnHandSupply(b.location_id, b.on_hand - b.hard_reserved) for b in balances),
        receipts=tuple(
            ReceiptSupply(
                id=r.id,
                receipt_number=r.receipt_number,
                location_id=r.location_id,
                qty=r.quantity,
                expected_arrival=from_db(r.expected_arrival_time),
                status=r.status,
            )
            for r in receipts
        ),
        demand=tuple(demand),
    )
    return snapshot, {r.id: r for r in receipts}, demand_rows


load_snapshot = _load_snapshot  # read-only use: ATP and timeline views


def _stored_line(r: OrderLine) -> StoredLinePlan:
    return StoredLinePlan(
        line_id=r.id,
        planned_location_id=r.planned_location_id,
        allocated_qty=r.allocated_qty,
        pegged_qty=r.pegged_qty,
        short_qty=r.short_qty,
        promised_date=r.promised_date,
        promise_basis=PromiseBasis(r.promise_basis) if r.promise_basis else None,
        promise_reason=r.promise_reason,
    )


def _stored_peg(a: Allocation) -> StoredPeg:
    return StoredPeg(
        id=a.id,
        line_id=a.order_line_id,
        location_id=a.location_id,
        source_type=SourceType(a.source_type),
        receipt_id=a.receipt_id,
        qty=a.qty,
        available_date=a.available_date,
    )


def _plan_dict(s: StoredLinePlan | None) -> dict | None:
    if s is None:
        return None
    return {
        "planned_location_id": s.planned_location_id,
        "allocated_qty": s.allocated_qty,
        "pegged_qty": s.pegged_qty,
        "short_qty": s.short_qty,
        "promised_date": s.promised_date,
        "promise_basis": s.promise_basis,
        "promise_reason": s.promise_reason,
    }


# --------------------------------------------------------------------------- writing


def _apply(session: Session, ctx: RequestContext, sku: Sku, diff: PlanDiff, lines_by_id: dict[int, OrderLine]) -> None:
    version = sku.plan_version
    now = to_db(ctx.now)

    if diff.pegs_to_delete:
        session.execute(delete(Allocation).where(Allocation.id.in_(diff.pegs_to_delete)))
    for peg_id, p in diff.pegs_to_update:
        session.execute(
            update(Allocation)
            .where(Allocation.id == peg_id)
            .values(qty=p.qty, available_date=p.available_date, location_id=p.location_id, plan_version=version)
        )
    for p in diff.pegs_to_insert:
        session.add(
            Allocation(
                order_line_id=p.line_id,
                order_id=lines_by_id[p.line_id].order_id,
                sku_id=sku.id,
                location_id=p.location_id,
                source_type=p.source_type.value,
                receipt_id=p.receipt_id,
                qty=p.qty,
                available_date=p.available_date,
                plan_version=version,
            )
        )

    for lp in diff.line_updates:
        row = lines_by_id[lp.line_id]
        before = _stored_line(row) if row.plan_version is not None else None
        row.planned_location_id = lp.planned_location_id
        row.allocated_qty = lp.allocated_qty
        row.pegged_qty = lp.pegged_qty
        row.short_qty = lp.short_qty
        row.promised_date = lp.promised_date
        row.promise_basis = lp.promise_basis.value
        row.promise_reason = lp.promise_reason
        row.plan_version = version
        row.planned_at = now
        audit.record(
            session, ctx, system=True, action="PLAN_CHANGED", entity_type="order_line", entity_id=row.id,
            order_id=row.order_id, sku_id=sku.id, location_id=lp.planned_location_id,
            before=_plan_dict(before), after=_plan_dict(_stored_line(row)),
        )

    for line_id in diff.lines_cleared:
        row = lines_by_id[line_id]
        before = _stored_line(row)
        row.planned_location_id = None
        row.allocated_qty = row.pegged_qty = row.short_qty = 0
        row.promised_date = None
        row.promise_basis = None
        row.promise_reason = None
        row.plan_version = None
        row.planned_at = now
        audit.record(
            session, ctx, system=True, action="PLAN_CLEARED", entity_type="order_line", entity_id=row.id,
            order_id=row.order_id, sku_id=sku.id, before=_plan_dict(before),
        )
    session.flush()


def refresh_order_summaries(session: Session, order_ids: Iterable[int]) -> None:
    """Denormalized list fields on orders (SCHEMA 4.9). They are always derivable, and the user's version is not bumped."""
    ids = sorted(set(order_ids))
    if not ids:
        return
    session.flush()
    from app.db.models import ExceptionRow  # local import keeps the module graph simple

    open_lines = (
        select(
            OrderLine.order_id,
            func.max(OrderLine.effective_promised_date).label("promised"),
            func.max(func.datediff(OrderLine.effective_promised_date, Order.requested_ship_date)).label("late"),
        )
        .join(Order, Order.id == OrderLine.order_id)
        .where(OrderLine.order_id.in_(ids), OrderLine.deleted_at.is_(None), OrderLine.open_qty > 0)
        .group_by(OrderLine.order_id)
    )
    line_stats = {r.order_id: r for r in session.execute(open_lines)}
    exc_stats = {
        r.order_id: r
        for r in session.execute(
            select(
                ExceptionRow.order_id,
                func.count().label("n"),
                func.max(ExceptionRow.severity).label("sev"),
            )
            .where(ExceptionRow.order_id.in_(ids), ExceptionRow.status != "RESOLVED")
            .group_by(ExceptionRow.order_id)
        )
    }
    weights = {"HIGH": 3, "MED": 2, "LOW": 1}
    for order_id, priority in session.execute(select(Order.id, Order.priority).where(Order.id.in_(ids))):
        ls = line_stats.get(order_id)
        es = exc_stats.get(order_id)
        count = es.n if es else 0
        late = max(int(ls.late or 0), 0) if ls else 0
        risk = 0 if count == 0 else int(es.sev) * 10 + weights[priority] + min(late, 30)
        session.execute(
            update(Order)
            .where(Order.id == order_id)
            .values(promised_date=ls.promised if ls else None, open_exception_count=count, risk_score=risk)
            .execution_options(synchronize_session=False)
        )
    for obj in list(session.identity_map.values()):
        if isinstance(obj, Order) and obj.id in ids:
            session.expire(obj, ["promised_date", "open_exception_count", "risk_score", "updated_at"])

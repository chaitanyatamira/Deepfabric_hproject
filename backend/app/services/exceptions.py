"""Exception derivation and lifecycle (RULES 9).

Two kinds of exception:

* Condition exceptions are re-derived from the current plan on every
  recompute. They open when the condition holds and resolve automatically
  (CONDITION_CLEARED) when it stops.
* Event exceptions (PROMISE_SLIPPED, INBOUND_CANCELED) record something that
  happened and can't be re-derived from current state. They stay until the
  line closes, a user resolves them, or for slips, the promise gets back to
  its pre-slip baseline. A newer slip supersedes an older one.

Uniqueness of unresolved (line, type) rows is enforced by uq_exc_open_key.
Resolutions are flushed before inserts so a superseding row never collides.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import ExceptionRow, Order, OrderLine, Receipt, Sku
from app.db.timeutil import from_db, to_db
from app.engine import LinePlan, Location, PlanDiff, PromiseBasis, SkuPlan, SkuSnapshot, SourceType, atp_on, compute_atp
from app.engine.clock import local_date, local_today
from app.engine.diff import PromiseChange

from . import audit
from .context import RequestContext

SEVERITY = {
    "UNPROMISABLE": 5,
    "INBOUND_CANCELED": 5,
    "HIGH_PRI_NOT_ON_HAND": 4,
    "LATE_VS_REQUESTED": 4,
    "INBOUND_DELAYED": 3,
    "RECEIPT_OVERDUE": 3,
    "PROMISE_SLIPPED": 3,
    "BACKORDERED": 2,
    "OVERRIDE_UNSUPPORTED": 2,
}
EVENT_TYPES = frozenset({"PROMISE_SLIPPED", "INBOUND_CANCELED"})
CLOSED_ORDER_STATUSES = ("SHIPPED", "CANCELED")


@dataclass(frozen=True)
class Desired:
    type: str
    receipt_id: int | None
    details: dict


@dataclass
class SyncResult:
    count: int = 0
    order_ids: set[int] = field(default_factory=set)


def _iso(d: date | None) -> str | None:
    return d.isoformat() if d else None


# --------------------------------------------------------------------------- derivation


def derive_conditions(
    lp: LinePlan,
    line: OrderLine,
    order: Order,
    receipts_by_id: Mapping[int, Receipt],
    locations: Mapping[int, Location],
    ctx: RequestContext,
    atp_today: Mapping[int, int],
) -> dict[str, Desired]:
    cfg = ctx.settings.engine_config
    out: dict[str, Desired] = {}

    if lp.promise_basis is PromiseBasis.UNPROMISABLE:
        out["UNPROMISABLE"] = Desired("UNPROMISABLE", None, {"short_qty": lp.short_qty})

    if order.priority == "HIGH" and lp.allocated_qty < lp.open_qty:
        out["HIGH_PRI_NOT_ON_HAND"] = Desired(
            "HIGH_PRI_NOT_ON_HAND", None, {"allocated_qty": lp.allocated_qty, "open_qty": lp.open_qty}
        )

    effective = line.override_date or lp.promised_date
    if order.requested_ship_date and effective and effective > order.requested_ship_date:
        out["LATE_VS_REQUESTED"] = Desired(
            "LATE_VS_REQUESTED",
            None,
            {
                "requested_ship_date": _iso(order.requested_ship_date),
                "effective_promised_date": _iso(effective),
                "days_late": (effective - order.requested_ship_date).days,
            },
        )

    for peg in lp.pegs:
        if peg.source_type is not SourceType.RECEIPT:
            continue
        r = receipts_by_id[peg.receipt_id]
        loc = locations[r.location_id]
        today = local_today(ctx.now, loc, cfg)
        original = local_date(from_db(r.original_expected_arrival), loc, cfg)
        expected = local_date(from_db(r.expected_arrival_time), loc, cfg)
        overdue = expected < today
        info = {
            "receipt_number": r.receipt_number,
            "original_arrival": _iso(original),
            "expected_arrival": _iso(expected),
            "overdue": overdue,
        }
        if (expected > original or overdue) and "INBOUND_DELAYED" not in out:
            out["INBOUND_DELAYED"] = Desired("INBOUND_DELAYED", r.id, info)
        if overdue and "RECEIPT_OVERDUE" not in out:
            out["RECEIPT_OVERDUE"] = Desired("RECEIPT_OVERDUE", r.id, info)

    if lp.backordered_qty > 0:
        alternatives = [
            {"location_id": loc_id, "code": locations[loc_id].code, "atp_today": qty}
            for loc_id, qty in sorted(atp_today.items())
            if loc_id != lp.planned_location_id and qty >= lp.open_qty and locations[loc_id].is_active
        ]
        out["BACKORDERED"] = Desired(
            "BACKORDERED",
            None,
            {"pegged_qty": lp.pegged_qty, "short_qty": lp.short_qty, "alternatives": alternatives},
        )

    if line.override_date and (lp.promised_date is None or line.override_date < lp.promised_date):
        out["OVERRIDE_UNSUPPORTED"] = Desired(
            "OVERRIDE_UNSUPPORTED",
            None,
            {"override_date": _iso(line.override_date), "computed_promised_date": _iso(lp.promised_date)},
        )
    return out


# --------------------------------------------------------------------------- sync


def _is_slip(change: PromiseChange, sku: Sku, locations: Mapping[int, Location], ctx: RequestContext) -> bool:
    """A promise that moved later only because time passed is not a slip (RULES 9).

    No promise can be earlier than the location's earliest ship date (local today + handling); a lead-time
    estimate no earlier than local today + lead time + handling. Those floors rise by a day every day. So the old
    promise, with its old basis and location, counts from no earlier than its floor today, and the move is a slip
    only if the new date is later than both. Stock on hand promised for "today", a lead-time estimate, and an
    overdue receipt (planned as arriving today) therefore don't slip just because a day passed. A receipt-backed
    promise in the future sits above its floor, so any later move of it is still a slip.
    """
    if not change.slipped:
        return False
    if change.new is None or change.old_location_id is None or change.old_location_id not in locations:
        return True
    loc = locations[change.old_location_id]
    days = loc.handling_days
    if change.old_basis is PromiseBasis.ESTIMATED_LEAD_TIME and sku.lead_time_days is not None:
        days += sku.lead_time_days
    floor = local_today(ctx.now, loc, ctx.settings.engine_config) + timedelta(days=days)
    return change.new > max(change.old, floor)


def sync_for_sku(
    session: Session,
    ctx: RequestContext,
    *,
    sku: Sku,
    plan: SkuPlan,
    diff: PlanDiff,
    snapshot: SkuSnapshot,
    demand_rows: Mapping[int, tuple[OrderLine, Order]],
    lines_by_id: Mapping[int, OrderLine],
    receipts_by_id: Mapping[int, Receipt],
    locations: Mapping[int, Location],
) -> SyncResult:
    result = SyncResult()
    now = to_db(ctx.now)

    atp = compute_atp(snapshot, plan, locations, ctx.now, ctx.settings.engine_config)
    atp_today = {
        loc_id: atp_on(points, local_today(ctx.now, locations[loc_id], ctx.settings.engine_config))
        for loc_id, points in atp.items()
    }

    desired: dict[tuple[int, str], Desired] = {}
    plan_lines = {lp.line_id: lp for lp in plan.lines}
    for lp in plan.lines:
        line, order = demand_rows[lp.line_id]
        for d in derive_conditions(lp, line, order, receipts_by_id, locations, ctx, atp_today).values():
            desired[(lp.line_id, d.type)] = d

    slips = {
        c.line_id: c
        for c in diff.promise_changes
        if c.line_id in plan_lines and _is_slip(c, sku, locations, ctx)
    }
    canceled: dict[int, list[int]] = {}
    if diff.dropped_receipt_pegs:
        dropped_ids = {rid for _, rid in diff.dropped_receipt_pegs}
        canceled_ids = set(
            session.scalars(select(Receipt.id).where(Receipt.id.in_(dropped_ids), Receipt.status == "CANCELED"))
        )
        for line_id, rid in diff.dropped_receipt_pegs:
            if rid in canceled_ids and line_id in plan_lines:
                canceled.setdefault(line_id, []).append(rid)

    existing = session.scalars(
        select(ExceptionRow)
        .where(ExceptionRow.sku_id == sku.id, ExceptionRow.status != "RESOLVED")
        .with_for_update()
    ).all()
    order_status = _order_statuses(session, {e.order_id for e in existing})

    def resolve(row: ExceptionRow, resolution: str) -> None:
        row.status = "RESOLVED"
        row.resolved_at = now
        row.resolved_by = "SYSTEM"
        row.resolution = resolution
        row.last_evaluated_at = now
        result.count += 1
        result.order_ids.add(row.order_id)
        audit.record(
            session, ctx, system=True, action="EXCEPTION_RESOLVED", entity_type="exception", entity_id=row.id,
            order_id=row.order_id, sku_id=sku.id, after={"type": row.type, "resolution": resolution},
        )

    slip_baselines: dict[int, str | None] = {}
    seen: set[tuple[int, str]] = set()
    for row in existing:
        key = (row.order_line_id, row.type)
        seen.add(key)
        lp = plan_lines.get(row.order_line_id)

        if lp is None:
            line = lines_by_id.get(row.order_line_id) or session.get(OrderLine, row.order_line_id)
            if order_status.get(row.order_id) in CLOSED_ORDER_STATUSES:
                resolve(row, "ORDER_CLOSED")
            elif line is None or line.deleted_at is not None or line.is_closed:
                resolve(row, "LINE_CLOSED")
            else:
                resolve(row, "CONDITION_CLEARED")  # e.g. fully released: nothing left to plan
            continue

        if row.type == "PROMISE_SLIPPED":
            baseline = (row.details or {}).get("baseline")
            if row.order_line_id in slips:
                slip_baselines[row.order_line_id] = baseline
                resolve(row, "SUPERSEDED")
            elif baseline and lp.promised_date and lp.promised_date.isoformat() <= baseline:
                resolve(row, "CONDITION_CLEARED")
            continue

        if row.type == "INBOUND_CANCELED":
            new_ids = canceled.pop(row.order_line_id, [])
            if new_ids:
                ids = sorted(set((row.details or {}).get("receipt_ids", [])) | set(new_ids))
                row.details = {**(row.details or {}), "receipt_ids": ids}
                row.last_evaluated_at = now
                result.count += 1
            continue

        want = desired.get(key)
        if want is None:
            resolve(row, "CONDITION_CLEARED")
        elif (row.details, row.receipt_id, row.severity) != (want.details, want.receipt_id, SEVERITY[row.type]):
            row.details = want.details
            row.receipt_id = want.receipt_id
            row.severity = SEVERITY[row.type]
            row.last_evaluated_at = now
            result.count += 1
            result.order_ids.add(row.order_id)

    session.flush()  # resolutions first, so superseding rows don't hit uq_exc_open_key

    def open_(line_id: int, type_: str, receipt_id: int | None, details: dict) -> None:
        line, order = demand_rows[line_id]
        row = ExceptionRow(
            order_id=order.id, order_line_id=line_id, sku_id=sku.id, type=type_, severity=SEVERITY[type_],
            status="OPEN", receipt_id=receipt_id, details=details, first_detected_at=now, last_evaluated_at=now,
        )
        session.add(row)
        session.flush()
        result.count += 1
        result.order_ids.add(order.id)
        audit.record(
            session, ctx, system=True, action="EXCEPTION_OPENED", entity_type="exception", entity_id=row.id,
            order_id=order.id, sku_id=sku.id, after={"type": type_, "details": details},
        )

    for (line_id, type_), d in sorted(desired.items()):
        if (line_id, type_) not in seen:
            open_(line_id, type_, d.receipt_id, d.details)

    for line_id, change in sorted(slips.items()):
        baseline = slip_baselines.get(line_id) or _iso(change.old)
        open_(
            line_id,
            "PROMISE_SLIPPED",
            None,
            {"previous_promise": _iso(change.old), "new_promise": _iso(change.new), "baseline": baseline},
        )

    for line_id, rids in sorted(canceled.items()):
        open_(line_id, "INBOUND_CANCELED", rids[0], {"receipt_ids": sorted(rids)})

    return result


def _order_statuses(session: Session, order_ids: set[int]) -> dict[int, str]:
    if not order_ids:
        return {}
    return dict(session.execute(select(Order.id, Order.status).where(Order.id.in_(order_ids))).all())

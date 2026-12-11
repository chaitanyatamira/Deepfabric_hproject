"""Planner actions on lines and exceptions (RULES 8, 9). Expedite lives in receipts.py, release/split in orders.py."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import ExceptionRow, LocationRow, OrderLine
from app.db.timeutil import to_db

from . import audit, planning
from .context import RequestContext
from .errors import Conflict, NotFound, ValidationFailed, check_version
from .exceptions import EVENT_TYPES
from .locking import lock_skus
from .orders import LockedOrder, lock_order, line_dict

PLANNED = ("CONFIRMED", "FULFILLING")


def _reason(reason: str | None, action: str) -> str:
    if not reason or not reason.strip():
        raise ValidationFailed(f"reason is required to {action}")
    return reason.strip()


def _open_line(lo: LockedOrder, line_id: int) -> OrderLine:
    if lo.order.status not in PLANNED:
        raise Conflict(f"order {lo.order.order_number} is {lo.order.status}", code="invalid_state")
    ln = lo.line(line_id)
    if ln.deleted_at is not None or ln.open_qty <= 0:
        raise Conflict(f"line {line_id} has nothing left to plan", code="invalid_state")
    return ln


# --------------------------------------------------------------------------- override (RULES 8.3)


def override_promise(session: Session, ctx: RequestContext, order_id: int, line_id: int, *,
                     override_date: date, reason: str, expected_version: int) -> OrderLine:
    reason = _reason(reason, "override a promise")
    lo = lock_order(session, order_id)
    check_version("order", order_id, expected_version, lo.order.version)
    ln = _open_line(lo, line_id)
    before = {"override_date": ln.override_date, "computed_promised_date": ln.promised_date}
    ln.override_date = override_date
    ln.override_reason = reason
    ln.override_by = ctx.actor_id
    ln.override_at = to_db(ctx.now)
    ln.version += 1
    lo.order.version += 1
    audit.record(session, ctx, action="PROMISE_OVERRIDDEN", entity_type="order_line", entity_id=ln.id,
                 order_id=order_id, sku_id=ln.sku_id, reason=reason, before=before,
                 after={"override_date": override_date, "computed_promised_date": ln.promised_date})
    planning.recompute_sku(session, ctx, ln.sku_id)  # re-evaluates LATE / OVERRIDE_UNSUPPORTED
    return ln


def clear_override(session: Session, ctx: RequestContext, order_id: int, line_id: int, *,
                   expected_version: int) -> OrderLine:
    lo = lock_order(session, order_id)
    check_version("order", order_id, expected_version, lo.order.version)
    ln = lo.line(line_id)
    if ln.override_date is None:
        return ln
    before = {"override_date": ln.override_date, "override_reason": ln.override_reason}
    ln.override_date = ln.override_reason = ln.override_by = ln.override_at = None
    ln.version += 1
    lo.order.version += 1
    audit.record(session, ctx, action="PROMISE_OVERRIDE_CLEARED", entity_type="order_line", entity_id=ln.id,
                 order_id=order_id, sku_id=ln.sku_id, before=before)
    planning.recompute_sku(session, ctx, ln.sku_id)
    return ln


# --------------------------------------------------------------------------- reassign (RULES 8.2)


@dataclass(frozen=True)
class ReassignResult:
    line: OrderLine
    previous_location_id: int | None
    previous_promised_date: date | None
    new_promised_date: date | None


def reassign_location(session: Session, ctx: RequestContext, order_id: int, line_id: int, *, location_id: int,
                      reason: str, expected_version: int, force: bool = False) -> ReassignResult:
    """Pins the line to `location_id`. Unless forced, the new promise must be no later than the current one (EC-P07)."""
    reason = _reason(reason, "reassign a line")
    loc = session.get(LocationRow, location_id)
    if loc is None:
        raise ValidationFailed(f"unknown location_id {location_id}")
    if not loc.is_active and not force:
        raise ValidationFailed(f"location {loc.code} is inactive; pass force=true to use it anyway")
    lo = lock_order(session, order_id)
    check_version("order", order_id, expected_version, lo.order.version)
    ln = _open_line(lo, line_id)
    prev_loc, prev_date = ln.planned_location_id, ln.promised_date
    before = line_dict(ln)

    ln.preferred_location_id = location_id
    ln.version += 1
    lo.order.version += 1
    result = planning.recompute_sku(session, ctx, ln.sku_id)
    new_date = result.plan.line(ln.id).promised_date

    worse = prev_date is not None and (new_date is None or new_date > prev_date)
    if worse and not force:
        # Raising rolls back the whole transaction, including the recompute.
        raise ValidationFailed(
            f"{loc.code} cannot fulfill by {prev_date.isoformat()}; pass force=true to reassign anyway",
            code="reassign_later",
            details={"current_promised_date": prev_date, "proposed_promised_date": new_date,
                     "proposed_reason": result.plan.line(ln.id).promise_reason},
        )
    audit.record(session, ctx, action="LINE_REASSIGNED", entity_type="order_line", entity_id=ln.id,
                 order_id=order_id, sku_id=ln.sku_id, location_id=location_id, reason=reason,
                 before={**before, "planned_location_id": prev_loc, "promised_date": prev_date},
                 after={**line_dict(ln), "planned_location_id": location_id, "promised_date": new_date,
                        "forced": force and worse})
    return ReassignResult(ln, prev_loc, prev_date, new_date)


# --------------------------------------------------------------------------- exceptions (RULES 9)


def _lock_exception(session: Session, exception_id: int) -> ExceptionRow:
    sku_id = session.scalar(select(ExceptionRow.sku_id).where(ExceptionRow.id == exception_id))
    if sku_id is None:
        raise NotFound(f"exception {exception_id} not found")
    lock_skus(session, [sku_id])  # recompute writes exceptions under the same lock
    return session.execute(
        select(ExceptionRow).where(ExceptionRow.id == exception_id).with_for_update()
        .execution_options(populate_existing=True)
    ).scalar_one()


def acknowledge_exception(session: Session, ctx: RequestContext, exception_id: int, *,
                          note: str | None = None) -> ExceptionRow:
    row = _lock_exception(session, exception_id)
    if row.status == "ACKNOWLEDGED":
        return row
    if row.status == "RESOLVED":
        raise Conflict("exception is already resolved", code="invalid_state")
    row.status = "ACKNOWLEDGED"
    row.acknowledged_by = ctx.actor_id
    row.acknowledged_at = to_db(ctx.now)
    row.ack_note = note
    audit.record(session, ctx, action="EXCEPTION_ACKNOWLEDGED", entity_type="exception", entity_id=row.id,
                 order_id=row.order_id, sku_id=row.sku_id, reason=note, after={"type": row.type})
    return row


def resolve_exception(session: Session, ctx: RequestContext, exception_id: int, *,
                      note: str | None = None) -> ExceptionRow:
    """Only event exceptions can be resolved by hand. Conditions resolve themselves when they clear."""
    row = _lock_exception(session, exception_id)
    if row.status == "RESOLVED":
        return row
    if row.type not in EVENT_TYPES:
        raise ValidationFailed(
            f"{row.type} resolves automatically when the condition clears; acknowledge it instead",
            code="auto_resolving_exception",
        )
    row.status = "RESOLVED"
    row.resolved_at = to_db(ctx.now)
    row.resolved_by = "USER"
    row.resolution = "MANUAL"
    audit.record(session, ctx, action="EXCEPTION_RESOLVED", entity_type="exception", entity_id=row.id,
                 order_id=row.order_id, sku_id=row.sku_id, reason=note,
                 after={"type": row.type, "resolution": "MANUAL"})
    planning.refresh_order_summaries(session, [row.order_id])
    return row

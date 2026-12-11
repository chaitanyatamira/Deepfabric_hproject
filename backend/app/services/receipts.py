"""Inbound receipts (RULES 5).

Every write locks the receipt's SKU first (locking.py), then the receipt row,
and finishes with a recompute of that SKU in the same transaction.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import LocationRow, Receipt, ReceiptHistory, Sku
from app.db.timeutil import from_db, to_db

from . import audit, inventory, planning
from .context import RequestContext
from .errors import Conflict, NotFound, ValidationFailed, check_version
from .locking import lock_skus

OPEN = ("PLANNED", "IN_TRANSIT")


def receipt_dict(r: Receipt) -> dict[str, Any]:
    return {
        "receipt_number": r.receipt_number,
        "status": r.status,
        "quantity": r.quantity,
        "expected_arrival_time": from_db(r.expected_arrival_time),
        "received_qty": r.received_qty,
        "version": r.version,
    }


def _db_time(value: datetime, field: str) -> datetime:
    if value.tzinfo is None:
        raise ValidationFailed(f"{field} must include a timezone (UTC)")
    return to_db(value)


def _history(session: Session, ctx: RequestContext, r: Receipt, change_type: str, **kw: Any) -> None:
    session.add(ReceiptHistory(receipt_id=r.id, change_type=change_type, actor_id=ctx.actor_id, **kw))


def _lock_receipt(session: Session, receipt_id: int) -> Receipt:
    sku_id = session.scalar(select(Receipt.sku_id).where(Receipt.id == receipt_id))
    if sku_id is None:
        raise NotFound(f"receipt {receipt_id} not found")
    lock_skus(session, [sku_id])  # sku_id is immutable, so there's nothing to re-check after locking
    return session.execute(
        select(Receipt).where(Receipt.id == receipt_id).with_for_update().execution_options(populate_existing=True)
    ).scalar_one()


def _require_open(r: Receipt, action: str) -> None:
    if r.status not in OPEN:
        raise Conflict(f"cannot {action} receipt {r.receipt_number}: it is {r.status}", code="invalid_state")


# --------------------------------------------------------------------------- create


@dataclass(frozen=True)
class NewReceipt:
    receipt_number: str
    sku_id: int
    location_id: int
    quantity: int
    expected_arrival: datetime
    status: str = "PLANNED"


def _validate_new(session: Session, item: NewReceipt) -> list[str]:
    errors = []
    if not item.receipt_number or not item.receipt_number.strip():
        errors.append("receipt_number is required")
    if item.quantity is None or item.quantity <= 0:
        errors.append("quantity must be > 0")
    if item.status not in OPEN:
        errors.append("status must be PLANNED or IN_TRANSIT")
    if item.expected_arrival is None or item.expected_arrival.tzinfo is None:
        errors.append("expected_arrival must include a timezone (UTC)")
    if session.get(Sku, item.sku_id) is None:
        errors.append(f"unknown sku_id {item.sku_id}")
    if session.get(LocationRow, item.location_id) is None:
        errors.append(f"unknown location_id {item.location_id}")
    return errors


def _insert(session: Session, ctx: RequestContext, item: NewReceipt) -> Receipt:
    arrival = to_db(item.expected_arrival)
    r = Receipt(
        receipt_number=item.receipt_number.strip(),
        sku_id=item.sku_id,
        location_id=item.location_id,
        quantity=item.quantity,
        status=item.status,
        expected_arrival_time=arrival,
        original_expected_arrival=arrival,
        version=1,
        created_by=ctx.actor_id,
    )
    session.add(r)
    try:
        session.flush()
    except IntegrityError as exc:  # lost a race on uq_receipts_number
        raise Conflict(f"receipt_number {r.receipt_number} already exists", code="duplicate_receipt_number") from exc
    _history(session, ctx, r, "CREATED", new_expected_arrival=arrival, new_quantity=r.quantity, new_status=r.status)
    audit.record(
        session, ctx, action="RECEIPT_CREATED", entity_type="receipt", entity_id=r.id,
        sku_id=r.sku_id, location_id=r.location_id, after=receipt_dict(r),
    )
    return r


def _existing_numbers(session: Session, numbers: list[str]) -> set[str]:
    return set(session.scalars(select(Receipt.receipt_number).where(Receipt.receipt_number.in_(numbers))))


def create_receipt(session: Session, ctx: RequestContext, item: NewReceipt) -> Receipt:
    return bulk_create_receipts(session, ctx, [item])[0]


def bulk_create_receipts(session: Session, ctx: RequestContext, items: list[NewReceipt]) -> list[Receipt]:
    """All or nothing (EC-R17); one recompute per SKU at the end."""
    if not items:
        raise ValidationFailed("no receipts given")
    row_errors: dict[int, list[str]] = {}
    numbers = [i.receipt_number.strip() for i in items if i.receipt_number]
    taken = _existing_numbers(session, numbers)
    seen: set[str] = set()
    for idx, item in enumerate(items):
        errs = _validate_new(session, item)
        num = (item.receipt_number or "").strip()
        if num in taken:
            errs.append(f"receipt_number {num} already exists")
        elif num in seen:
            errs.append(f"receipt_number {num} appears twice in this request")
        seen.add(num)
        if errs:
            row_errors[idx] = errs
    if row_errors:
        if len(items) == 1 and any("already exists" in e for e in row_errors[0]):
            raise Conflict(row_errors[0][0], code="duplicate_receipt_number")
        raise ValidationFailed("invalid receipts", details={"rows": row_errors})

    lock_skus(session, {i.sku_id for i in items})
    created = [_insert(session, ctx, item) for item in items]
    planning.recompute_skus(session, ctx, {r.sku_id for r in created})
    return created


# --------------------------------------------------------------------------- edits


def update_receipt(
    session: Session,
    ctx: RequestContext,
    receipt_id: int,
    *,
    expected_version: int,
    expected_arrival: datetime | None = None,
    quantity: int | None = None,
    status: str | None = None,
    reason: str | None = None,
) -> Receipt:
    """Edit arrival, quantity, or advance PLANNED -> IN_TRANSIT (RULES 5.3). SKU/location are immutable."""
    r = _lock_receipt(session, receipt_id)
    _require_open(r, "edit")
    check_version("receipt", r.id, expected_version, r.version)
    if quantity is not None and quantity <= 0:
        raise ValidationFailed("quantity must be > 0")
    if status is not None and status not in OPEN:
        raise ValidationFailed("use the receive or cancel actions to change status to RECEIVED or CANCELED")
    if status == "PLANNED" and r.status == "IN_TRANSIT":
        raise ValidationFailed("a receipt cannot go back from IN_TRANSIT to PLANNED")  # EC-R19

    before = receipt_dict(r)
    new_arrival = _db_time(expected_arrival, "expected_arrival") if expected_arrival else r.expected_arrival_time
    new_qty = quantity if quantity is not None else r.quantity
    new_status = status or r.status
    if (new_arrival, new_qty, new_status) == (r.expected_arrival_time, r.quantity, r.status):
        return r  # nothing to change; no version bump

    _history(
        session, ctx, r, "STATUS_CHANGED" if new_status != r.status else "EDITED",
        old_expected_arrival=r.expected_arrival_time, new_expected_arrival=new_arrival,
        old_quantity=r.quantity, new_quantity=new_qty, old_status=r.status, new_status=new_status, reason=reason,
    )
    r.expected_arrival_time, r.quantity, r.status = new_arrival, new_qty, new_status
    r.version += 1
    audit.record(
        session, ctx, action="RECEIPT_UPDATED", entity_type="receipt", entity_id=r.id, sku_id=r.sku_id,
        location_id=r.location_id, before=before, after=receipt_dict(r), reason=reason,
    )
    planning.recompute_sku(session, ctx, r.sku_id)
    return r


def expedite_receipt(
    session: Session, ctx: RequestContext, receipt_id: int, *, new_arrival: datetime, reason: str, expected_version: int
) -> Receipt:
    """Planner action (RULES 8.1): earlier only, not in the past, reason required."""
    if not reason or not reason.strip():
        raise ValidationFailed("reason is required to expedite a receipt")
    r = _lock_receipt(session, receipt_id)
    _require_open(r, "expedite")
    check_version("receipt", r.id, expected_version, r.version)
    new_db = _db_time(new_arrival, "new_arrival")
    if new_arrival < ctx.now:
        raise ValidationFailed("new arrival is in the past")  # EC-R11
    if new_db >= r.expected_arrival_time:
        raise ValidationFailed("expedite must move the arrival earlier; use an edit to delay it")

    before = receipt_dict(r)
    _history(session, ctx, r, "EXPEDITED", old_expected_arrival=r.expected_arrival_time,
             new_expected_arrival=new_db, reason=reason)
    r.expected_arrival_time = new_db
    r.version += 1
    audit.record(
        session, ctx, action="RECEIPT_EXPEDITED", entity_type="receipt", entity_id=r.id, sku_id=r.sku_id,
        location_id=r.location_id, before=before, after=receipt_dict(r), reason=reason,
    )
    planning.recompute_sku(session, ctx, r.sku_id)
    return r


@dataclass(frozen=True)
class ExternalUpdateResult:
    receipt: Receipt
    ignored_stale: bool


def apply_external_eta(
    session: Session, ctx: RequestContext, receipt_id: int, *, expected_arrival: datetime, source_updated_at: datetime
) -> ExternalUpdateResult:
    """Vendor or carrier feed. Out-of-order messages are ignored (EC-R16)."""
    r = _lock_receipt(session, receipt_id)
    _require_open(r, "update")
    src = _db_time(source_updated_at, "source_updated_at")
    if r.source_updated_at is not None and src <= r.source_updated_at:
        return ExternalUpdateResult(r, ignored_stale=True)
    new_arrival = _db_time(expected_arrival, "expected_arrival")
    before = receipt_dict(r)
    _history(session, ctx, r, "EXTERNAL_UPDATE", old_expected_arrival=r.expected_arrival_time,
             new_expected_arrival=new_arrival, source_updated_at=src)
    r.expected_arrival_time = new_arrival
    r.source_updated_at = src
    r.version += 1
    audit.record(
        session, ctx, action="RECEIPT_ETA_FEED", entity_type="receipt", entity_id=r.id, sku_id=r.sku_id,
        location_id=r.location_id, before=before, after=receipt_dict(r),
    )
    planning.recompute_sku(session, ctx, r.sku_id)
    return ExternalUpdateResult(r, ignored_stale=False)


# --------------------------------------------------------------------------- receive / cancel


@dataclass(frozen=True)
class ReceiveResult:
    receipt: Receipt
    already_received: bool


def receive_receipt(
    session: Session, ctx: RequestContext, receipt_id: int, *, received_qty: int | None = None
) -> ReceiveResult:
    """Idempotent (RULES 5.2). The row lock serializes receives; the unique ledger key is the backstop."""
    r = _lock_receipt(session, receipt_id)
    if r.status == "RECEIVED":
        return ReceiveResult(r, already_received=True)  # EC-R01
    if r.status == "CANCELED":
        raise Conflict(f"receipt {r.receipt_number} is canceled", code="invalid_state")  # EC-R03
    qty = r.quantity if received_qty is None else received_qty
    if qty <= 0:
        raise ValidationFailed("received_qty must be > 0; cancel the receipt instead")  # EC-R07

    before = receipt_dict(r)
    bal = inventory.lock_balance(session, r.sku_id, r.location_id)
    inventory.apply_ledger(session, ctx, bal, delta=qty, source_type="RECEIPT", source_id=r.id)
    _history(session, ctx, r, "STATUS_CHANGED", old_status=r.status, new_status="RECEIVED",
             old_quantity=r.quantity, new_quantity=qty)
    r.status = "RECEIVED"
    r.received_qty = qty
    r.received_at = to_db(ctx.now)
    r.version += 1
    audit.record(
        session, ctx, action="RECEIPT_RECEIVED", entity_type="receipt", entity_id=r.id, sku_id=r.sku_id,
        location_id=r.location_id, before=before, after={**receipt_dict(r), "variance": qty - r.quantity},
    )
    planning.recompute_sku(session, ctx, r.sku_id)
    return ReceiveResult(r, already_received=False)


@dataclass(frozen=True)
class CancelResult:
    receipt: Receipt
    already_canceled: bool


def cancel_receipt(
    session: Session, ctx: RequestContext, receipt_id: int, *, reason: str, expected_version: int | None = None
) -> CancelResult:
    r = _lock_receipt(session, receipt_id)
    if r.status == "CANCELED":
        return CancelResult(r, already_canceled=True)  # EC-R05
    if r.status == "RECEIVED":
        raise Conflict(  # EC-R04
            f"receipt {r.receipt_number} is already received; use an inventory adjustment",
            code="invalid_state",
        )
    check_version("receipt", r.id, expected_version, r.version)
    if not reason or not reason.strip():
        raise ValidationFailed("reason is required to cancel a receipt")

    before = receipt_dict(r)
    _history(session, ctx, r, "STATUS_CHANGED", old_status=r.status, new_status="CANCELED", reason=reason)
    r.status = "CANCELED"
    r.canceled_at = to_db(ctx.now)
    r.cancel_reason = reason
    r.version += 1
    audit.record(
        session, ctx, action="RECEIPT_CANCELED", entity_type="receipt", entity_id=r.id, sku_id=r.sku_id,
        location_id=r.location_id, before=before, after=receipt_dict(r), reason=reason,
    )
    planning.recompute_sku(session, ctx, r.sku_id)
    return CancelResult(r, already_canceled=False)

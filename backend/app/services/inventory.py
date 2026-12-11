"""On-hand stock: adjustments and the ledger (RULES 6, SCHEMA 4.5-4.6).

inventory_balances.on_hand changes only through apply_ledger(), always
together with an inventory_ledger row, so on_hand always equals the sum of the
ledger deltas.
"""
from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.dialects.mysql import insert
from sqlalchemy.orm import Session

from app.db.models import InventoryBalance, InventoryLedger, LocationRow

from . import audit, planning
from .context import RequestContext
from .errors import NotFound, StaleVersion, ValidationFailed
from .locking import lock_skus


def lock_balance(session: Session, sku_id: int, location_id: int) -> InventoryBalance:
    """Create the row if missing, then lock it. The caller must already hold the SKU lock."""
    session.execute(
        insert(InventoryBalance)
        .values(sku_id=sku_id, location_id=location_id, on_hand=0, hard_reserved=0, version=1)
        .on_duplicate_key_update(sku_id=InventoryBalance.sku_id)
    )
    return session.execute(
        select(InventoryBalance)
        .where(InventoryBalance.sku_id == sku_id, InventoryBalance.location_id == location_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).scalar_one()


def apply_ledger(
    session: Session,
    ctx: RequestContext,
    balance: InventoryBalance,
    *,
    delta: int,
    source_type: str,
    source_id: int | None,
    reason: str | None = None,
) -> InventoryLedger:
    balance.on_hand += delta
    balance.version += 1
    entry = InventoryLedger(
        sku_id=balance.sku_id,
        location_id=balance.location_id,
        delta=delta,
        on_hand_after=balance.on_hand,
        source_type=source_type,
        source_id=source_id,
        reason=reason,
        actor_id=ctx.actor_id,
        request_id=ctx.request_id,
    )
    session.add(entry)
    session.flush()  # surfaces uq_ledger_source / CHECK violations here
    return entry


@dataclass(frozen=True)
class AdjustmentResult:
    on_hand: int
    hard_reserved: int
    ledger_id: int


def adjust(
    session: Session,
    ctx: RequestContext,
    *,
    sku_id: int,
    location_id: int,
    delta: int,
    reason: str,
    expected_version: int | None = None,
) -> AdjustmentResult:
    if not reason or not reason.strip():
        raise ValidationFailed("reason is required for inventory adjustments")  # EC-P01
    if delta == 0:
        raise ValidationFailed("delta must be non-zero")
    if session.get(LocationRow, location_id) is None:
        raise NotFound(f"location {location_id} not found")

    lock_skus(session, [sku_id])
    bal = lock_balance(session, sku_id, location_id)
    if expected_version is not None and bal.version != expected_version:
        raise StaleVersion("inventory_balance", sku_id, expected_version, bal.version)
    if bal.on_hand + delta < 0:
        raise ValidationFailed(f"on-hand would become {bal.on_hand + delta}")  # EC-P02
    if bal.on_hand + delta < bal.hard_reserved:
        raise ValidationFailed(  # EC-P03
            f"on-hand would drop below the {bal.hard_reserved} units released to shipments"
        )

    before = {"on_hand": bal.on_hand}
    entry = apply_ledger(session, ctx, bal, delta=delta, source_type="ADJUSTMENT", source_id=None, reason=reason)
    audit.record(
        session, ctx, action="INVENTORY_ADJUSTED", entity_type="inventory_balance", entity_id=entry.id,
        sku_id=sku_id, location_id=location_id, reason=reason,
        before=before, after={"on_hand": bal.on_hand, "delta": delta},
    )
    planning.recompute_sku(session, ctx, sku_id)
    return AdjustmentResult(bal.on_hand, bal.hard_reserved, entry.id)

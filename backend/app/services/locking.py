"""Lock ordering (RULES 4.8).

Every write that can change a plan follows one global order:

    1. SKU rows, ascending id   (SELECT ... FOR UPDATE)
    2. then the entity rows     (receipt, order, balance, ...)

Because SKUs always come first and in a fixed order, two transactions can never
hold each other's next lock. The SKU lock also serializes recomputes for that
SKU. Locks are held until commit; the set held is kept in session.info.
"""
from __future__ import annotations

from collections.abc import Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Sku

from .errors import Conflict, NotFound

_KEY = "locked_sku_ids"


def locked_skus(session: Session) -> set[int]:
    return session.info.setdefault(_KEY, set())


def lock_skus(session: Session, sku_ids: Iterable[int]) -> dict[int, Sku]:
    wanted = sorted(set(sku_ids))
    held = locked_skus(session)
    new = [i for i in wanted if i not in held]
    if held and new and min(new) < max(held):
        # Taking a lower id after a higher one breaks the ordering. Callers must
        # gather every SKU they will touch up front.
        raise RuntimeError(f"lock order violation: holding {sorted(held)}, asked for {new}")
    rows: dict[int, Sku] = {}
    for sku_id in new:  # one statement per row keeps the lock order explicit
        sku = session.execute(select(Sku).where(Sku.id == sku_id).with_for_update()).scalar_one_or_none()
        if sku is None:
            raise NotFound(f"SKU {sku_id} not found")
        rows[sku_id] = sku
        held.add(sku_id)
    for sku_id in wanted:
        if sku_id not in rows:
            rows[sku_id] = session.get(Sku, sku_id)
    return rows


def require_locked(session: Session, sku_id: int) -> None:
    if sku_id not in locked_skus(session):
        raise RuntimeError(f"SKU {sku_id} must be locked before recompute")


def assert_covered(session: Session, sku_ids: Iterable[int]) -> None:
    """Re-check after locking the entity: if its SKU set changed in between, the caller must retry."""
    missing = set(sku_ids) - locked_skus(session)
    if missing:
        raise Conflict("record changed concurrently; retry the request", code="concurrent_change")


def reset(session: Session) -> None:
    session.info.pop(_KEY, None)

"""Recalculate every SKU's plan (RULES 4).

Plans are recomputed whenever something changes a SKU. Some inputs change on their own as time
passes: each location's "today" rolls over at its local midnight, a receipt becomes overdue, an
on-hand promise can no longer be today. This job picks those up, the way a nightly replan does.

Each SKU is its own short transaction under its SKU lock, so the job never blocks the whole
system, and it is safe to run while users work or from several processes at once.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings, get_settings
from app.db.models import Sku

from .context import RequestContext
from .locking import lock_skus
from .planning import recompute_sku
from .tx import run_in_transaction

log = logging.getLogger("control_tower.replan")


@dataclass
class ReplanReport:
    skus: int = 0
    skus_changed: int = 0
    promise_changes: int = 0
    exception_changes: int = 0
    failed: list[int] = field(default_factory=list)


def replan_all(factory: sessionmaker[Session], *, now: datetime | None = None,
               settings: Settings | None = None) -> ReplanReport:
    """Recompute every SKU as the system (no user). A failing SKU is logged and skipped."""
    ctx = RequestContext(actor_id=None, now=now or datetime.now(UTC), settings=settings or get_settings())
    with factory() as s:
        sku_ids = list(s.scalars(select(Sku.id).order_by(Sku.id)))
    report = ReplanReport(skus=len(sku_ids))
    for sku_id in sku_ids:
        def work(s: Session, sku_id: int = sku_id):
            lock_skus(s, [sku_id])
            return recompute_sku(s, ctx, sku_id)
        try:
            result = run_in_transaction(factory, work)
        except Exception:  # one bad SKU must not stop the rest
            log.exception("replan failed for SKU %s", sku_id)
            report.failed.append(sku_id)
            continue
        if not result.diff.is_empty:
            report.skus_changed += 1
        report.promise_changes += len(result.diff.promise_changes)
        report.exception_changes += result.exception_changes
    return report

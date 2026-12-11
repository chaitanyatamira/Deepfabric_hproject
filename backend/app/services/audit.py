"""Append-only audit trail (RULES 10). Every write path calls record()."""
from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.db.models import AuditLog
from app.db.timeutil import to_db

from .context import RequestContext


def record(
    session: Session,
    ctx: RequestContext,
    *,
    action: str,
    entity_type: str,
    entity_id: int,
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
    reason: str | None = None,
    order_id: int | None = None,
    sku_id: int | None = None,
    location_id: int | None = None,
    system: bool = False,
) -> None:
    session.add(
        AuditLog(
            occurred_at=to_db(ctx.now),
            actor_type="SYSTEM" if system else "USER",
            actor_id=None if system else ctx.actor_id,
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            order_id=order_id,
            sku_id=sku_id,
            location_id=location_id,
            reason=reason,
            before_json=before,
            after_json=after,
            request_id=ctx.request_id,
            ai_interaction_id=ctx.ai_interaction_id,
        )
    )

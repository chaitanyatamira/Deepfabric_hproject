"""The AI audit trail: one `ai_interactions` row per model call (RULES 11).

Rows are written in their own short transactions, after the model call, so a slow or failed
call never holds database locks, and a failure is logged even when the request then errors.
"""
from __future__ import annotations

from typing import Any

from fastapi.encoders import jsonable_encoder
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.db.models import AiInteraction, Order, User
from app.db.timeutil import to_db
from app.services.context import RequestContext
from app.services.errors import NotFound
from app.services.tx import run_in_transaction

from .llm import LlmFailure, LlmResult


def log_call(factory: sessionmaker[Session], ctx: RequestContext, *, feature: str, prompt_version: str, model: str,
             prompt_text: str, context: dict[str, Any], input_text: str | None = None, order_id: int | None = None,
             result: LlmResult | None = None, failure: LlmFailure | None = None, proposal: Any = None,
             entity_versions: Any = None) -> int:
    """Store one call. `failure` makes it FAILED; otherwise it is GENERATED and waits for a decision."""
    def work(s: Session) -> int:
        src = failure or result
        row = AiInteraction(
            feature=feature, user_id=ctx.actor_id, order_id=order_id, input_text=input_text,
            context_json=jsonable_encoder(context), prompt_version=prompt_version,
            model=(src.model if src and src.model else model), prompt_text=prompt_text,
            response_text=src.text if src else None,
            proposal_json=jsonable_encoder(proposal) if proposal is not None else None,
            entity_versions=entity_versions,
            status="FAILED" if failure else "GENERATED",
            error_message=failure.error.message if failure else None,
            input_tokens=src.input_tokens if src else None, output_tokens=src.output_tokens if src else None,
            latency_ms=src.latency_ms if src else None, created_at=to_db(ctx.now), updated_at=to_db(ctx.now),
        )
        s.add(row)
        s.flush()
        return row.id
    return run_in_transaction(factory, work)


def lock(session: Session, interaction_id: int) -> AiInteraction:
    row = session.execute(select(AiInteraction).where(AiInteraction.id == interaction_id).with_for_update()
                          .execution_options(populate_existing=True)).scalar_one_or_none()
    if row is None:
        raise NotFound(f"AI interaction {interaction_id} not found")
    return row


def summary_out(row: AiInteraction, order_number: str | None = None, user: str | None = None) -> dict[str, Any]:
    return {
        "id": row.id, "feature": row.feature, "status": row.status, "order_id": row.order_id,
        "order_number": order_number, "user": user, "model": row.model, "prompt_version": row.prompt_version,
        "input_text": row.input_text, "error_message": row.error_message,
        "input_tokens": row.input_tokens, "output_tokens": row.output_tokens, "latency_ms": row.latency_ms,
        "decided_at": row.decided_at, "created_at": row.created_at,
    }


def detail_out(session: Session, row: AiInteraction) -> dict[str, Any]:
    """Everything stored: what the model saw, what it said, what we made of it, and what the user did."""
    order_number = session.scalar(select(Order.order_number).where(Order.id == row.order_id)) if row.order_id else None
    users = dict(session.execute(select(User.id, User.display_name)).all())
    return {
        **summary_out(row, order_number, users.get(row.user_id)),
        "decided_by": users.get(row.decided_by) if row.decided_by else None,
        "prompt_text": row.prompt_text, "context": row.context_json, "response_text": row.response_text,
        "proposal": row.proposal_json, "entity_versions": row.entity_versions, "apply_result": row.apply_result,
    }


def list_interactions(session: Session, *, feature: str | None, order_id: int | None, status: str | None,
                      limit: int, offset: int) -> dict[str, Any]:
    from sqlalchemy import func

    q = select(AiInteraction)
    if feature:
        q = q.where(AiInteraction.feature == feature)
    if order_id is not None:
        q = q.where(AiInteraction.order_id == order_id)
    if status:
        q = q.where(AiInteraction.status == status)
    total = session.scalar(select(func.count()).select_from(q.subquery()))
    rows = session.scalars(q.order_by(AiInteraction.id.desc()).limit(limit).offset(offset)).all()
    oids = {r.order_id for r in rows if r.order_id}
    numbers = dict(session.execute(select(Order.id, Order.order_number).where(Order.id.in_(oids))).all()) if oids else {}
    users = dict(session.execute(select(User.id, User.display_name)).all())
    return {"items": [summary_out(r, numbers.get(r.order_id), users.get(r.user_id)) for r in rows],
            "total": total, "limit": limit, "offset": offset}

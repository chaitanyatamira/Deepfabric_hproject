"""AI endpoints (RULES 11). Generation calls the model; preview, apply and reject never do."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session, sessionmaker

from app.ai import notes, store, summary
from app.ai.llm import LlmClient
from app.db.models import AiInteraction
from app.services.context import RequestContext
from app.services.errors import NotFound

from ..deps import get_ctx, get_factory, get_llm, get_session

router = APIRouter(prefix="/ai", tags=["ai"])

Feature = Literal["NOTE_TO_ACTIONS", "EXCEPTION_SUMMARY"]
Status = Literal["GENERATED", "FAILED", "REJECTED", "APPLIED"]


class NoteIn(BaseModel):
    model_config = {"extra": "forbid"}
    text: str = Field(min_length=1, max_length=notes.MAX_NOTE)
    order_id: int | None = None


class ActionsIn(BaseModel):
    model_config = {"extra": "forbid"}
    action_ids: list[str] = Field(min_length=1, max_length=50)


@router.post("/orders/{order_id}/exception-summary")
def exception_summary(order_id: int, ctx: RequestContext = Depends(get_ctx),
                      factory: sessionmaker[Session] = Depends(get_factory), llm: LlmClient = Depends(get_llm)):
    """Advisory: explains the order's exceptions and suggests next steps. Changes nothing."""
    return summary.generate(factory, ctx, llm, order_id)


@router.post("/notes/interpret", status_code=201)
def interpret_note(body: NoteIn, ctx: RequestContext = Depends(get_ctx),
                   factory: sessionmaker[Session] = Depends(get_factory), llm: LlmClient = Depends(get_llm)):
    """Turns a note into a stored proposal with a preview. Changes nothing until /apply."""
    return notes.interpret(factory, ctx, llm, body.text, body.order_id)


@router.post("/interactions/{interaction_id}/preview")
def preview(interaction_id: int, body: ActionsIn, ctx: RequestContext = Depends(get_ctx),
            factory: sessionmaker[Session] = Depends(get_factory)):
    return notes.preview(factory, ctx, interaction_id, body.action_ids)


@router.post("/interactions/{interaction_id}/apply")
def apply(interaction_id: int, body: ActionsIn, ctx: RequestContext = Depends(get_ctx),
          factory: sessionmaker[Session] = Depends(get_factory)):
    return notes.apply(factory, ctx, interaction_id, body.action_ids)


@router.post("/interactions/{interaction_id}/reject", status_code=204)
def reject(interaction_id: int, ctx: RequestContext = Depends(get_ctx),
           factory: sessionmaker[Session] = Depends(get_factory)):
    notes.reject(factory, ctx, interaction_id)
    return Response(status_code=204)


@router.get("/interactions")
def list_interactions(feature: Feature | None = None, order_id: int | None = None, status: Status | None = None,
                      limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0),
                      session: Session = Depends(get_session), _: RequestContext = Depends(get_ctx)):
    return store.list_interactions(session, feature=feature, order_id=order_id, status=status,
                                   limit=limit, offset=offset)


@router.get("/interactions/{interaction_id}")
def get_interaction(interaction_id: int, session: Session = Depends(get_session),
                    _: RequestContext = Depends(get_ctx)):
    row = session.get(AiInteraction, interaction_id)
    if row is None:
        raise NotFound(f"AI interaction {interaction_id} not found")
    return store.detail_out(session, row)

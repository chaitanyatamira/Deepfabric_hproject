from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.db.models import Order
from app.services import planner
from app.services.context import RequestContext

from .. import schemas as S
from .. import views
from ..deps import get_ctx, get_executor, get_session
from ..executor import Executor

router = APIRouter(tags=["exceptions"])


@router.get("/exceptions", response_model=S.Page[S.ExceptionOut])
def list_exceptions(
    status: Literal["ACTIVE", "OPEN", "ACKNOWLEDGED", "RESOLVED", "ALL"] = "ACTIVE",
    type: list[S.ExceptionType] | None = Query(None),
    priority: list[S.Priority] | None = Query(None),
    order_id: int | None = None, sku_id: int | None = None, receipt_id: int | None = None,
    sort: Literal["-risk", "oldest", "newest"] = "-risk",
    limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0),
    session: Session = Depends(get_session), _: RequestContext = Depends(get_ctx),
):
    return views.list_exceptions(session, views.ExceptionFilters(
        status=status, type=type, priority=priority, order_id=order_id, sku_id=sku_id, receipt_id=receipt_id,
        sort=sort, limit=limit, offset=offset))


def _out(s: Session, row) -> S.ExceptionOut:
    s.flush()
    return views.exception_out(row, s.get(Order, row.order_id))


@router.post("/exceptions/{exception_id}/acknowledge", response_model=S.ExceptionOut)
def acknowledge(exception_id: int, body: S.NoteIn | None = None, ctx: RequestContext = Depends(get_ctx),
                ex: Executor = Depends(get_executor)):
    return ex.run(ctx, lambda s: _out(s, planner.acknowledge_exception(
        s, ctx, exception_id, note=body.note if body else None)))


@router.post("/exceptions/{exception_id}/resolve", response_model=S.ExceptionOut)
def resolve(exception_id: int, body: S.NoteIn | None = None, ctx: RequestContext = Depends(get_ctx),
            ex: Executor = Depends(get_executor)):
    """Event exceptions only (PROMISE_SLIPPED, INBOUND_CANCELED). Condition exceptions resolve themselves."""
    return ex.run(ctx, lambda s: _out(s, planner.resolve_exception(
        s, ctx, exception_id, note=body.note if body else None)))


@router.get("/audit", response_model=S.Page[S.AuditOut], tags=["audit"])
def audit_log(entity_type: str | None = None, entity_id: int | None = None, order_id: int | None = None,
              sku_id: int | None = None, action: str | None = None,
              limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0),
              session: Session = Depends(get_session), _: RequestContext = Depends(get_ctx)):
    return views.list_audit(session, entity_type=entity_type, entity_id=entity_id, order_id=order_id,
                            sku_id=sku_id, action=action, limit=limit, offset=offset)

from __future__ import annotations

from fastapi import APIRouter, Depends, Header, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import InventoryBalance
from app.services import inventory
from app.services.context import RequestContext

from .. import schemas as S
from ..deps import get_ctx, get_executor, get_session
from ..executor import Executor, Idem

router = APIRouter(tags=["inventory"])


@router.get("/inventory", response_model=list[S.BalanceOut])
def list_balances(sku_id: int | None = None, location_id: int | None = None,
                  session: Session = Depends(get_session), _: RequestContext = Depends(get_ctx)):
    q = select(InventoryBalance).order_by(InventoryBalance.sku_id, InventoryBalance.location_id)
    if sku_id:
        q = q.where(InventoryBalance.sku_id == sku_id)
    if location_id:
        q = q.where(InventoryBalance.location_id == location_id)
    return session.scalars(q).all()


@router.post("/inventory/adjustments", status_code=201, response_model=S.BalanceOut)
def adjust(body: S.AdjustmentIn, request: Request, dry_run: bool = False, ctx: RequestContext = Depends(get_ctx),
           ex: Executor = Depends(get_executor), idempotency_key: str | None = Header(None)):
    def work(s: Session):
        inventory.adjust(s, ctx, sku_id=body.sku_id, location_id=body.location_id, delta=body.delta,
                         reason=body.reason, expected_version=body.expected_version)
        s.flush()
        bal = s.get(InventoryBalance, (body.sku_id, body.location_id))
        s.refresh(bal)
        return S.BalanceOut.model_validate(bal)
    return ex.run(ctx, work, idem=Idem.build(idempotency_key, "POST", request.url.path, body),
                  dry_run=dry_run, status_code=201)

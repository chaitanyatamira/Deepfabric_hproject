from __future__ import annotations

from fastapi import APIRouter, Depends, Header, Request
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.db.models import Customer, LocationRow, Sku
from app.services import catalog
from app.services.context import RequestContext
from app.services.errors import NotFound

from .. import schemas as S
from .. import views
from ..deps import get_ctx, get_executor, get_session
from ..executor import Executor, Idem
from ._common import patch_fields

router = APIRouter(tags=["catalog"])


# --------------------------------------------------------------------------- locations


@router.get("/locations", response_model=list[S.LocationOut])
def list_locations(session: Session = Depends(get_session), _: RequestContext = Depends(get_ctx)):
    return session.scalars(select(LocationRow).order_by(LocationRow.code)).all()


@router.get("/locations/{location_id}", response_model=S.LocationOut)
def get_location(location_id: int, session: Session = Depends(get_session), _: RequestContext = Depends(get_ctx)):
    row = session.get(LocationRow, location_id)
    if row is None:
        raise NotFound(f"location {location_id} not found")
    return row


@router.post("/locations", status_code=201, response_model=S.LocationOut)
def create_location(body: S.LocationIn, request: Request, ctx: RequestContext = Depends(get_ctx),
                    ex: Executor = Depends(get_executor), idempotency_key: str | None = Header(None)):
    def work(s: Session):
        return S.LocationOut.model_validate(catalog.create_location(s, ctx, **body.model_dump()))
    return ex.run(ctx, work, idem=Idem.build(idempotency_key, "POST", request.url.path, body), status_code=201)


@router.patch("/locations/{location_id}", response_model=S.LocationOut)
def update_location(location_id: int, body: S.LocationPatch, ctx: RequestContext = Depends(get_ctx),
                    ex: Executor = Depends(get_executor)):
    fields = patch_fields(body, nullable={"timezone"})
    return ex.run(ctx, lambda s: S.LocationOut.model_validate(
        catalog.update_location(s, ctx, location_id, expected_version=body.expected_version, **fields)))


# --------------------------------------------------------------------------- skus


@router.get("/skus", response_model=list[S.SkuOut])
def list_skus(q: str | None = None, include_inactive: bool = False, session: Session = Depends(get_session),
              _: RequestContext = Depends(get_ctx)):
    query = select(Sku).order_by(Sku.sku_code)
    if not include_inactive:
        query = query.where(Sku.is_active.is_(True))
    if q:
        query = query.where(or_(Sku.sku_code.like(f"%{q}%"), Sku.name.like(f"%{q}%")))
    return session.scalars(query).all()


@router.get("/skus/{sku_id}", response_model=S.SkuOut)
def get_sku(sku_id: int, session: Session = Depends(get_session), _: RequestContext = Depends(get_ctx)):
    row = session.get(Sku, sku_id)
    if row is None:
        raise NotFound(f"SKU {sku_id} not found")
    return row


@router.post("/skus", status_code=201, response_model=S.SkuOut)
def create_sku(body: S.SkuIn, request: Request, ctx: RequestContext = Depends(get_ctx),
               ex: Executor = Depends(get_executor), idempotency_key: str | None = Header(None)):
    def work(s: Session):
        return S.SkuOut.model_validate(catalog.create_sku(s, ctx, **body.model_dump()))
    return ex.run(ctx, work, idem=Idem.build(idempotency_key, "POST", request.url.path, body), status_code=201)


@router.patch("/skus/{sku_id}", response_model=S.SkuOut)
def update_sku(sku_id: int, body: S.SkuPatch, ctx: RequestContext = Depends(get_ctx),
               ex: Executor = Depends(get_executor)):
    fields = patch_fields(body, nullable={"uom", "lead_time_days"})
    return ex.run(ctx, lambda s: S.SkuOut.model_validate(
        catalog.update_sku(s, ctx, sku_id, expected_version=body.expected_version, **fields)))


@router.get("/skus/{sku_id}/atp", response_model=S.AtpOut)
def sku_atp(sku_id: int, session: Session = Depends(get_session), ctx: RequestContext = Depends(get_ctx)):
    return views.atp(session, ctx, sku_id)


# --------------------------------------------------------------------------- customers


@router.get("/customers", response_model=list[S.CustomerOut])
def list_customers(q: str | None = None, session: Session = Depends(get_session), _: RequestContext = Depends(get_ctx)):
    query = select(Customer).order_by(Customer.name)
    if q:
        query = query.where(Customer.name.like(f"%{q}%"))
    return session.scalars(query).all()


@router.post("/customers", status_code=201, response_model=S.CustomerOut)
def create_customer(body: S.CustomerIn, request: Request, ctx: RequestContext = Depends(get_ctx),
                    ex: Executor = Depends(get_executor), idempotency_key: str | None = Header(None)):
    def work(s: Session):
        return S.CustomerOut.model_validate(catalog.create_customer(s, ctx, **body.model_dump()))
    return ex.run(ctx, work, idem=Idem.build(idempotency_key, "POST", request.url.path, body), status_code=201)

from __future__ import annotations

from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, Header, Query, Request, Response
from sqlalchemy.orm import Session

from app.services import orders as svc
from app.services import planner
from app.services.context import RequestContext

from .. import schemas as S
from .. import views
from ..deps import get_ctx, get_executor, get_session
from ..executor import Executor, Idem
from ._common import patch_fields

router = APIRouter(tags=["orders"])


def _new_lines(lines: list[S.OrderLineIn]) -> list[svc.NewLine]:
    return [svc.NewLine(ln.sku_id, ln.qty, ln.preferred_location_id) for ln in lines]


def _spec(o: S.OrderIn) -> svc.NewOrder:
    return svc.NewOrder(order_number=o.order_number, customer_name=o.customer_name, lines=_new_lines(o.lines),
                        priority=o.priority, requested_ship_date=o.requested_ship_date,
                        preferred_location_id=o.preferred_location_id, customer_id=o.customer_id, confirm=o.confirm)


# --------------------------------------------------------------------------- reads


@router.get("/orders", response_model=S.Page[S.OrderSummaryOut])
def list_orders(
    q: str | None = Query(None, description="Search order_number or customer name"),
    status: list[S.OrderStatus] | None = Query(None),
    priority: list[S.Priority] | None = Query(None),
    exception_type: list[S.ExceptionType] | None = Query(None),
    sku_id: int | None = None,
    location_id: int | None = Query(None, description="Orders with a line planned at this location"),
    promised_from: date | None = None, promised_to: date | None = None,
    requested_from: date | None = None, requested_to: date | None = None,
    sort: Literal["promised_date", "-risk", "oldest", "newest", "requested_date", "order_number"] = "promised_date",
    limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0),
    session: Session = Depends(get_session), _: RequestContext = Depends(get_ctx),
):
    return views.list_orders(session, views.OrderFilters(
        q=q, status=status, priority=priority, exception_type=exception_type, sku_id=sku_id,
        location_id=location_id, promised_from=promised_from, promised_to=promised_to, requested_from=requested_from,
        requested_to=requested_to, sort=sort, limit=limit, offset=offset))


@router.get("/orders/{order_id}", response_model=S.OrderDetailOut)
def get_order(order_id: int, session: Session = Depends(get_session), _: RequestContext = Depends(get_ctx)):
    return views.order_detail(session, order_id)


@router.get("/orders/{order_id}/timeline", response_model=list[S.TimelineSectionOut])
def get_timeline(order_id: int, session: Session = Depends(get_session), ctx: RequestContext = Depends(get_ctx)):
    return views.timeline(session, ctx, order_id)


# --------------------------------------------------------------------------- create / edit


@router.post("/orders", status_code=201, response_model=S.OrderDetailOut)
def create_order(body: S.OrderIn, request: Request, ctx: RequestContext = Depends(get_ctx),
                 ex: Executor = Depends(get_executor), idempotency_key: str | None = Header(None)):
    def work(s: Session):
        # Same path as bulk: validates, creates, optionally confirms, then replans once.
        (o,) = svc.bulk_create_orders(s, ctx, [_spec(body)])
        return views.order_detail(s, o.id)
    return ex.run(ctx, work, idem=Idem.build(idempotency_key, "POST", request.url.path, body), status_code=201)


@router.post("/orders/bulk", status_code=201, response_model=list[S.OrderSummaryOut])
def bulk_create(body: S.OrderBulkIn, request: Request, ctx: RequestContext = Depends(get_ctx),
                ex: Executor = Depends(get_executor), idempotency_key: str | None = Header(None)):
    def work(s: Session):
        created = svc.bulk_create_orders(s, ctx, [_spec(o) for o in body.orders])
        s.expire_all()
        return [views.order_summary(s, o) for o in created]
    return ex.run(ctx, work, idem=Idem.build(idempotency_key, "POST", request.url.path, body), status_code=201)


@router.patch("/orders/{order_id}", response_model=S.OrderDetailOut)
def update_order(order_id: int, body: S.OrderPatch, dry_run: bool = False, ctx: RequestContext = Depends(get_ctx),
                 ex: Executor = Depends(get_executor)):
    fields = patch_fields(body, nullable={"requested_ship_date", "preferred_location_id"})

    def work(s: Session):
        svc.update_order(s, ctx, order_id, expected_version=body.expected_version, **fields)
        return views.order_detail(s, order_id)
    return ex.run(ctx, work, dry_run=dry_run)


@router.delete("/orders/{order_id}", status_code=204)
def delete_draft(order_id: int, expected_version: int, ctx: RequestContext = Depends(get_ctx),
                 ex: Executor = Depends(get_executor)):
    ex.run(ctx, lambda s: svc.delete_draft_order(s, ctx, order_id, expected_version=expected_version))
    return Response(status_code=204)


@router.post("/orders/{order_id}/confirm", response_model=S.OrderDetailOut)
def confirm(order_id: int, body: S.VersionIn | None = None, dry_run: bool = False,
            ctx: RequestContext = Depends(get_ctx), ex: Executor = Depends(get_executor)):
    def work(s: Session):
        svc.confirm_order(s, ctx, order_id, expected_version=body.expected_version if body else None)
        return views.order_detail(s, order_id)
    return ex.run(ctx, work, dry_run=dry_run)


@router.post("/orders/{order_id}/cancel", response_model=S.OrderDetailOut)
def cancel(order_id: int, body: S.ReasonIn, dry_run: bool = False, ctx: RequestContext = Depends(get_ctx),
           ex: Executor = Depends(get_executor)):
    def work(s: Session):
        svc.cancel_order(s, ctx, order_id, reason=body.reason, expected_version=body.expected_version)
        return views.order_detail(s, order_id)
    return ex.run(ctx, work, dry_run=dry_run)


@router.post("/orders/{order_id}/lines", status_code=201, response_model=S.OrderDetailOut)
def add_line(order_id: int, body: S.AddLineIn, dry_run: bool = False, ctx: RequestContext = Depends(get_ctx),
             ex: Executor = Depends(get_executor)):
    def work(s: Session):
        svc.add_line(s, ctx, order_id, expected_version=body.expected_version,
                     line=svc.NewLine(body.sku_id, body.qty, body.preferred_location_id))
        return views.order_detail(s, order_id)
    return ex.run(ctx, work, dry_run=dry_run, status_code=201)


@router.patch("/orders/{order_id}/lines/{line_id}", response_model=S.OrderDetailOut)
def update_line(order_id: int, line_id: int, body: S.LinePatch, dry_run: bool = False,
                ctx: RequestContext = Depends(get_ctx), ex: Executor = Depends(get_executor)):
    fields = patch_fields(body, nullable={"preferred_location_id"})

    def work(s: Session):
        svc.update_line(s, ctx, order_id, line_id, expected_version=body.expected_version, **fields)
        return views.order_detail(s, order_id)
    return ex.run(ctx, work, dry_run=dry_run)


@router.delete("/orders/{order_id}/lines/{line_id}", response_model=S.OrderDetailOut)
def delete_line(order_id: int, line_id: int, expected_version: int, dry_run: bool = False,
                ctx: RequestContext = Depends(get_ctx), ex: Executor = Depends(get_executor)):
    def work(s: Session):
        svc.delete_line(s, ctx, order_id, line_id, expected_version=expected_version)
        return views.order_detail(s, order_id)
    return ex.run(ctx, work, dry_run=dry_run)


# --------------------------------------------------------------------------- planner actions & fulfillment


@router.post("/orders/{order_id}/lines/{line_id}/release", status_code=201, response_model=S.ShipmentOut)
def release(order_id: int, line_id: int, body: S.ReleaseIn, request: Request, dry_run: bool = False,
            ctx: RequestContext = Depends(get_ctx), ex: Executor = Depends(get_executor),
            idempotency_key: str | None = Header(None)):
    """Release on-hand units now. A qty below the line's open qty is a split shipment (RULES 8.4)."""
    def work(s: Session):
        sh = svc.release_line(s, ctx, order_id, line_id, qty=body.qty, reason=body.reason,
                              expected_version=body.expected_version)
        return S.ShipmentOut.model_validate(sh)
    return ex.run(ctx, work, idem=Idem.build(idempotency_key, "POST", request.url.path, body),
                  dry_run=dry_run, status_code=201)


@router.post("/shipments/{shipment_id}/ship", response_model=S.ShipmentOut)
def ship(shipment_id: int, ctx: RequestContext = Depends(get_ctx), ex: Executor = Depends(get_executor)):
    def work(s: Session):
        res = svc.ship_shipment(s, ctx, shipment_id)
        return S.ShipmentOut.model_validate(res.shipment).model_copy(update={"already_shipped": res.already_shipped})
    return ex.run(ctx, work)


@router.put("/orders/{order_id}/lines/{line_id}/override", response_model=S.OrderDetailOut)
def set_override(order_id: int, line_id: int, body: S.OverrideIn, dry_run: bool = False,
                 ctx: RequestContext = Depends(get_ctx), ex: Executor = Depends(get_executor)):
    def work(s: Session):
        planner.override_promise(s, ctx, order_id, line_id, override_date=body.override_date, reason=body.reason,
                                 expected_version=body.expected_version)
        return views.order_detail(s, order_id)
    return ex.run(ctx, work, dry_run=dry_run)


@router.delete("/orders/{order_id}/lines/{line_id}/override", response_model=S.OrderDetailOut)
def clear_override(order_id: int, line_id: int, expected_version: int, ctx: RequestContext = Depends(get_ctx),
                   ex: Executor = Depends(get_executor)):
    def work(s: Session):
        planner.clear_override(s, ctx, order_id, line_id, expected_version=expected_version)
        return views.order_detail(s, order_id)
    return ex.run(ctx, work)


@router.post("/orders/{order_id}/lines/{line_id}/reassign", response_model=S.ReassignOut)
def reassign(order_id: int, line_id: int, body: S.ReassignIn, dry_run: bool = False,
             ctx: RequestContext = Depends(get_ctx), ex: Executor = Depends(get_executor)):
    """Pin the line to another location. Refused (422 reassign_later) if that location can't do it as early, unless force=true."""
    def work(s: Session):
        res = planner.reassign_location(s, ctx, order_id, line_id, location_id=body.location_id, reason=body.reason,
                                        expected_version=body.expected_version, force=body.force)
        detail = views.order_detail(s, order_id)
        line = next(ln for ln in detail.lines if ln.id == line_id)
        return S.ReassignOut(line=line, previous_location_id=res.previous_location_id,
                             previous_promised_date=res.previous_promised_date,
                             new_promised_date=res.new_promised_date)
    return ex.run(ctx, work, dry_run=dry_run)

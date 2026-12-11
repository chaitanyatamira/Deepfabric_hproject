from __future__ import annotations

from fastapi import APIRouter, Depends, Header, Query, Request
from sqlalchemy.orm import Session

from app.db.models import Receipt
from app.services import receipts as svc
from app.services.context import RequestContext
from app.services.errors import NotFound

from .. import schemas as S
from .. import views
from ..deps import get_ctx, get_executor, get_session
from ..executor import Executor, Idem

router = APIRouter(tags=["receipts"])


def _new(body: S.ReceiptIn) -> svc.NewReceipt:
    return svc.NewReceipt(body.receipt_number, body.sku_id, body.location_id, body.quantity,
                          body.expected_arrival_time, body.status)


@router.get("/receipts", response_model=S.Page[S.ReceiptOut])
def list_receipts(sku_id: int | None = None, location_id: int | None = None,
                  status: list[S.ReceiptStatus] | None = Query(None), q: str | None = None,
                  limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0),
                  session: Session = Depends(get_session), ctx: RequestContext = Depends(get_ctx)):
    return views.list_receipts(session, ctx, sku_id=sku_id, location_id=location_id, status=status, q=q,
                               limit=limit, offset=offset)


@router.get("/receipts/{receipt_id}", response_model=S.ReceiptOut)
def get_receipt(receipt_id: int, session: Session = Depends(get_session), ctx: RequestContext = Depends(get_ctx)):
    r = session.get(Receipt, receipt_id)
    if r is None:
        raise NotFound(f"receipt {receipt_id} not found")
    return views.receipt_out(session, ctx, r, history=True)


@router.post("/receipts", status_code=201, response_model=S.ReceiptOut)
def create_receipt(body: S.ReceiptIn, request: Request, ctx: RequestContext = Depends(get_ctx),
                   ex: Executor = Depends(get_executor), idempotency_key: str | None = Header(None)):
    def work(s: Session):
        return views.receipt_out(s, ctx, svc.create_receipt(s, ctx, _new(body)))
    return ex.run(ctx, work, idem=Idem.build(idempotency_key, "POST", request.url.path, body), status_code=201)


@router.post("/receipts/bulk", status_code=201, response_model=list[S.ReceiptOut])
def bulk_create(body: S.ReceiptBulkIn, request: Request, ctx: RequestContext = Depends(get_ctx),
                ex: Executor = Depends(get_executor), idempotency_key: str | None = Header(None)):
    def work(s: Session):
        created = svc.bulk_create_receipts(s, ctx, [_new(r) for r in body.receipts])
        return [views.receipt_out(s, ctx, r) for r in created]
    return ex.run(ctx, work, idem=Idem.build(idempotency_key, "POST", request.url.path, body), status_code=201)


@router.patch("/receipts/{receipt_id}", response_model=S.ReceiptOut)
def update_receipt(receipt_id: int, body: S.ReceiptPatch, dry_run: bool = False,
                   ctx: RequestContext = Depends(get_ctx), ex: Executor = Depends(get_executor)):
    def work(s: Session):
        r = svc.update_receipt(s, ctx, receipt_id, expected_version=body.expected_version,
                               expected_arrival=body.expected_arrival_time, quantity=body.quantity,
                               status=body.status, reason=body.reason)
        return views.receipt_out(s, ctx, r)
    return ex.run(ctx, work, dry_run=dry_run)


@router.post("/receipts/{receipt_id}/receive", response_model=S.ReceiptOut)
def receive(receipt_id: int, body: S.ReceiveIn | None = None, ctx: RequestContext = Depends(get_ctx),
            ex: Executor = Depends(get_executor)):
    """Idempotent: receiving an already-received receipt returns 200 with already_received=true."""
    def work(s: Session):
        res = svc.receive_receipt(s, ctx, receipt_id, received_qty=body.received_qty if body else None)
        return views.receipt_out(s, ctx, res.receipt, already_received=res.already_received)
    return ex.run(ctx, work)


@router.post("/receipts/{receipt_id}/cancel", response_model=S.ReceiptOut)
def cancel(receipt_id: int, body: S.ReasonIn, dry_run: bool = False, ctx: RequestContext = Depends(get_ctx),
           ex: Executor = Depends(get_executor)):
    def work(s: Session):
        res = svc.cancel_receipt(s, ctx, receipt_id, reason=body.reason, expected_version=body.expected_version)
        return views.receipt_out(s, ctx, res.receipt, already_canceled=res.already_canceled)
    return ex.run(ctx, work, dry_run=dry_run)


@router.post("/receipts/{receipt_id}/expedite", response_model=S.ReceiptOut)
def expedite(receipt_id: int, body: S.ExpediteIn, dry_run: bool = False, ctx: RequestContext = Depends(get_ctx),
             ex: Executor = Depends(get_executor)):
    def work(s: Session):
        r = svc.expedite_receipt(s, ctx, receipt_id, new_arrival=body.new_arrival_time, reason=body.reason,
                                 expected_version=body.expected_version)
        return views.receipt_out(s, ctx, r)
    return ex.run(ctx, work, dry_run=dry_run)


@router.post("/receipts/{receipt_id}/eta-feed", response_model=S.ReceiptOut)
def eta_feed(receipt_id: int, body: S.EtaFeedIn, ctx: RequestContext = Depends(get_ctx),
             ex: Executor = Depends(get_executor)):
    """External vendor/carrier ETA. Messages older than the last applied one are ignored (ignored_stale=true)."""
    def work(s: Session):
        res = svc.apply_external_eta(s, ctx, receipt_id, expected_arrival=body.expected_arrival_time,
                                     source_updated_at=body.source_updated_at)
        return views.receipt_out(s, ctx, res.receipt, ignored_stale=res.ignored_stale)
    return ex.run(ctx, work)

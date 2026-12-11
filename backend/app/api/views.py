"""Read side: serializers, list/search/filter queries, order timeline, ATP.

Read-only: nothing here takes locks or writes. Write routes call the
serializers inside their transaction, so a response always reflects the
committed state.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date

from sqlalchemy import Select, and_, func, or_, select
from sqlalchemy.orm import Session

from app.db.models import (
    Allocation,
    AuditLog,
    ExceptionRow,
    InventoryBalance,
    InventoryLedger,
    Order,
    OrderLine,
    Receipt,
    ReceiptHistory,
    Shipment,
    Sku,
)
from app.db.timeutil import from_db
from app.engine import allocate, compute_atp
from app.engine.clock import local_date, local_today
from app.services import planning
from app.services.context import RequestContext
from app.services.errors import NotFound

from . import schemas as S

# --------------------------------------------------------------------------- serializers


def receipt_out(session: Session, ctx: RequestContext, r: Receipt, *, history: bool = False, **flags) -> S.ReceiptOut:
    locs = planning.load_locations(session)
    loc, cfg = locs[r.location_id], ctx.settings.engine_config
    expected = local_date(from_db(r.expected_arrival_time), loc, cfg)
    original = local_date(from_db(r.original_expected_arrival), loc, cfg)
    is_open = r.status in ("PLANNED", "IN_TRANSIT")
    delayed = is_open and (expected > original or expected < local_today(ctx.now, loc, cfg))
    dependents = session.scalar(
        select(func.count(func.distinct(Allocation.order_line_id))).where(Allocation.receipt_id == r.id)
    )
    hist = None
    if history:
        hist = [S.ReceiptHistoryOut.model_validate(h) for h in session.scalars(
            select(ReceiptHistory).where(ReceiptHistory.receipt_id == r.id).order_by(ReceiptHistory.id))]
    return S.ReceiptOut.model_validate({
        **{c: getattr(r, c) for c in (
            "id", "receipt_number", "sku_id", "location_id", "quantity", "status", "expected_arrival_time",
            "original_expected_arrival", "received_qty", "received_at", "canceled_at", "cancel_reason", "version")},
        "is_delayed": delayed, "dependent_lines": dependents or 0, "history": hist, **flags,
    })


def line_out(ln: OrderLine, pegs: list[Allocation], receipt_numbers: dict[int, str], sku_code: str | None) -> S.OrderLineOut:
    return S.OrderLineOut.model_validate({
        **{c: getattr(ln, c) for c in (
            "id", "line_no", "sku_id", "qty", "preferred_location_id", "released_qty", "shipped_qty", "canceled_qty",
            "open_qty", "planned_location_id", "allocated_qty", "pegged_qty", "short_qty", "backordered_qty",
            "promised_date", "promise_basis", "promise_reason", "override_date", "override_reason",
            "effective_promised_date")},
        "sku_code": sku_code,
        "deleted": ln.deleted_at is not None,
        "pegs": [
            {"location_id": p.location_id, "source_type": p.source_type, "receipt_id": p.receipt_id,
             "receipt_number": receipt_numbers.get(p.receipt_id) if p.receipt_id else None, "qty": p.qty,
             "available_date": p.available_date}
            for p in sorted(pegs, key=lambda p: (p.available_date, p.source_key))
        ],
    })


def exception_out(e: ExceptionRow, order: Order | None = None) -> S.ExceptionOut:
    data = {c.name: getattr(e, c.name) for c in ExceptionRow.__table__.columns if c.name != "open_key"}
    if order is not None:
        data |= {"order_number": order.order_number, "customer_name": order.customer_name,
                 "priority": order.priority, "order_risk_score": order.risk_score}
    return S.ExceptionOut.model_validate(data)


def _summary_data(o: Order, types: list[str]) -> dict:
    return {**{c.name: getattr(o, c.name) for c in Order.__table__.columns}, "exception_types": sorted(types)}


def _open_types(session: Session, order_ids: list[int]) -> dict[int, list[str]]:
    out: dict[int, list[str]] = defaultdict(list)
    if order_ids:
        for oid, t in session.execute(
            select(ExceptionRow.order_id, ExceptionRow.type).distinct()
            .where(ExceptionRow.order_id.in_(order_ids), ExceptionRow.status != "RESOLVED")
        ):
            out[oid].append(t)
    return out


def order_summary(session: Session, o: Order) -> S.OrderSummaryOut:
    return S.OrderSummaryOut.model_validate(_summary_data(o, _open_types(session, [o.id])[o.id]))


def order_detail(session: Session, order_id: int) -> S.OrderDetailOut:
    session.expire_all()  # writes in this session may have changed computed columns
    o = session.get(Order, order_id)
    if o is None:
        raise NotFound(f"order {order_id} not found")
    lines = list(session.scalars(select(OrderLine).where(OrderLine.order_id == order_id).order_by(OrderLine.line_no)))
    pegs: dict[int, list[Allocation]] = defaultdict(list)
    for a in session.scalars(select(Allocation).where(Allocation.order_id == order_id)):
        pegs[a.order_line_id].append(a)
    rids = {a.receipt_id for ps in pegs.values() for a in ps if a.receipt_id}
    numbers = dict(session.execute(select(Receipt.id, Receipt.receipt_number).where(Receipt.id.in_(rids))).all()) if rids else {}
    codes = dict(session.execute(select(Sku.id, Sku.sku_code).where(Sku.id.in_({ln.sku_id for ln in lines}))).all()) if lines else {}
    shipments = session.scalars(select(Shipment).where(Shipment.order_id == order_id).order_by(Shipment.id)).all()
    excs = session.scalars(
        select(ExceptionRow).where(ExceptionRow.order_id == order_id)
        .order_by((ExceptionRow.status == "RESOLVED"), ExceptionRow.severity.desc(), ExceptionRow.id)
    ).all()
    data = _summary_data(o, [e.type for e in excs if e.status != "RESOLVED"])
    data["exception_types"] = sorted(set(data["exception_types"]))
    return S.OrderDetailOut.model_validate({
        **data,
        "lines": [line_out(ln, pegs[ln.id], numbers, codes.get(ln.sku_id)) for ln in lines],
        "shipments": [S.ShipmentOut.model_validate(s) for s in shipments],
        "exceptions": [exception_out(e) for e in excs],
    })


# --------------------------------------------------------------------------- lists


def _page(session: Session, q: Select, limit: int, offset: int):
    total = session.scalar(select(func.count()).select_from(q.order_by(None).subquery()))
    return total, session.scalars(q.limit(limit).offset(offset)).all()


@dataclass
class OrderFilters:
    q: str | None = None
    status: list[str] | None = None
    priority: list[str] | None = None
    exception_type: list[str] | None = None
    sku_id: int | None = None
    location_id: int | None = None  # orders with a line planned at this location
    promised_from: date | None = None
    promised_to: date | None = None
    requested_from: date | None = None
    requested_to: date | None = None
    sort: str = "promised_date"
    limit: int = 50
    offset: int = 0


ORDER_SORTS = {
    "promised_date": lambda: [Order.promised_date.is_(None), Order.promised_date, Order.id],
    "-risk": lambda: [Order.risk_score.desc(), Order.promised_date.is_(None), Order.promised_date, Order.id],
    "oldest": lambda: [Order.created_at, Order.id],
    "newest": lambda: [Order.created_at.desc(), Order.id.desc()],
    "requested_date": lambda: [Order.requested_ship_date.is_(None), Order.requested_ship_date, Order.id],
    "order_number": lambda: [Order.order_number],
}


def list_orders(session: Session, f: OrderFilters) -> S.Page[S.OrderSummaryOut]:
    q = select(Order)
    if f.q:
        like = f"%{f.q.strip()}%"
        q = q.where(or_(Order.order_number.like(like), Order.customer_name.like(like)))
    if f.status:
        q = q.where(Order.status.in_(f.status))
    if f.priority:
        q = q.where(Order.priority.in_(f.priority))
    if f.exception_type:
        q = q.where(Order.id.in_(select(ExceptionRow.order_id).where(
            ExceptionRow.type.in_(f.exception_type), ExceptionRow.status != "RESOLVED")))
    if f.sku_id:
        q = q.where(Order.id.in_(select(OrderLine.order_id).where(
            OrderLine.sku_id == f.sku_id, OrderLine.deleted_at.is_(None))))
    if f.location_id:
        q = q.where(Order.id.in_(select(OrderLine.order_id).where(
            OrderLine.planned_location_id == f.location_id, OrderLine.deleted_at.is_(None))))
    for col, lo, hi in ((Order.promised_date, f.promised_from, f.promised_to),
                        (Order.requested_ship_date, f.requested_from, f.requested_to)):
        if lo:
            q = q.where(col >= lo)
        if hi:
            q = q.where(col <= hi)
    q = q.order_by(*ORDER_SORTS[f.sort]())
    total, rows = _page(session, q, f.limit, f.offset)
    types = _open_types(session, [o.id for o in rows])
    return S.Page[S.OrderSummaryOut](
        items=[S.OrderSummaryOut.model_validate(_summary_data(o, types[o.id])) for o in rows],
        total=total, limit=f.limit, offset=f.offset,
    )


@dataclass
class ExceptionFilters:
    status: str = "ACTIVE"  # ACTIVE = OPEN + ACKNOWLEDGED
    type: list[str] | None = None
    priority: list[str] | None = None
    order_id: int | None = None
    sku_id: int | None = None
    receipt_id: int | None = None
    sort: str = "-risk"
    limit: int = 50
    offset: int = 0


def list_exceptions(session: Session, f: ExceptionFilters) -> S.Page[S.ExceptionOut]:
    q = select(ExceptionRow, Order).join(Order, Order.id == ExceptionRow.order_id)
    if f.status == "ACTIVE":
        q = q.where(ExceptionRow.status != "RESOLVED")
    elif f.status != "ALL":
        q = q.where(ExceptionRow.status == f.status)
    if f.type:
        q = q.where(ExceptionRow.type.in_(f.type))
    if f.priority:
        q = q.where(Order.priority.in_(f.priority))
    for col, val in ((ExceptionRow.order_id, f.order_id), (ExceptionRow.sku_id, f.sku_id),
                     (ExceptionRow.receipt_id, f.receipt_id)):
        if val:
            q = q.where(col == val)
    sorts = {
        "-risk": [ExceptionRow.severity.desc(), Order.risk_score.desc(), ExceptionRow.first_detected_at, ExceptionRow.id],
        "oldest": [ExceptionRow.first_detected_at, ExceptionRow.id],
        "newest": [ExceptionRow.first_detected_at.desc(), ExceptionRow.id.desc()],
    }
    q = q.order_by(*sorts[f.sort])
    total = session.scalar(select(func.count()).select_from(q.order_by(None).subquery()))
    rows = session.execute(q.limit(f.limit).offset(f.offset)).all()
    return S.Page[S.ExceptionOut](items=[exception_out(e, o) for e, o in rows], total=total,
                                  limit=f.limit, offset=f.offset)


def list_receipts(session: Session, ctx: RequestContext, *, sku_id: int | None, location_id: int | None,
                  status: list[str] | None, q: str | None, limit: int, offset: int) -> S.Page[S.ReceiptOut]:
    query = select(Receipt)
    if sku_id:
        query = query.where(Receipt.sku_id == sku_id)
    if location_id:
        query = query.where(Receipt.location_id == location_id)
    if status:
        query = query.where(Receipt.status.in_(status))
    if q:
        query = query.where(Receipt.receipt_number.like(f"%{q.strip()}%"))
    total, rows = _page(session, query.order_by(Receipt.expected_arrival_time, Receipt.id), limit, offset)
    return S.Page[S.ReceiptOut](items=[receipt_out(session, ctx, r) for r in rows], total=total, limit=limit,
                                offset=offset)


def list_audit(session: Session, *, entity_type: str | None, entity_id: int | None, order_id: int | None,
               sku_id: int | None, action: str | None, limit: int, offset: int) -> S.Page[S.AuditOut]:
    q = select(AuditLog)
    for col, val in ((AuditLog.entity_type, entity_type), (AuditLog.entity_id, entity_id),
                     (AuditLog.order_id, order_id), (AuditLog.sku_id, sku_id), (AuditLog.action, action)):
        if val is not None:
            q = q.where(col == val)
    total, rows = _page(session, q.order_by(AuditLog.id.desc()), limit, offset)
    return S.Page[S.AuditOut](items=[S.AuditOut.model_validate(r) for r in rows], total=total, limit=limit,
                              offset=offset)


# --------------------------------------------------------------------------- ATP & timeline


def _fresh_plan(session: Session, ctx: RequestContext, sku_id: int):
    sku = session.get(Sku, sku_id)
    if sku is None:
        raise NotFound(f"SKU {sku_id} not found")
    locations = planning.load_locations(session)
    snapshot, _, _ = planning.load_snapshot(session, sku, locations)
    plan = allocate(snapshot, locations, ctx.now, ctx.settings.engine_config)
    return sku, locations, snapshot, plan


def atp(session: Session, ctx: RequestContext, sku_id: int) -> S.AtpOut:
    _, locations, snapshot, plan = _fresh_plan(session, ctx, sku_id)
    points = compute_atp(snapshot, plan, locations, ctx.now, ctx.settings.engine_config)
    return S.AtpOut(sku_id=sku_id, as_of=ctx.now, locations={
        loc: [S.AtpPointOut(date=p.date, cumulative_supply=p.cumulative_supply,
                            cumulative_allocated=p.cumulative_allocated, atp=p.atp) for p in pts]
        for loc, pts in points.items()
    })


KIND_ORDER = {"HISTORY": 0, "LEDGER": 1, "ON_HAND": 2, "RECEIPT": 3, "DEMAND": 4}


def timeline(session: Session, ctx: RequestContext, order_id: int) -> list[S.TimelineSectionOut]:
    """Supply and demand for each open line's SKU, scoped to the line's planned (or preferred) location."""
    order = session.get(Order, order_id)
    if order is None:
        raise NotFound(f"order {order_id} not found")
    cfg = ctx.settings.engine_config
    sections = []
    lines = session.scalars(select(OrderLine).where(
        OrderLine.order_id == order_id, OrderLine.deleted_at.is_(None)).order_by(OrderLine.line_no)).all()
    for ln in lines:
        sku, locations, snapshot, plan = _fresh_plan(session, ctx, ln.sku_id)
        loc_id = ln.planned_location_id or ln.preferred_location_id or order.preferred_location_id
        loc = locations.get(loc_id) if loc_id else None
        events: list[S.TimelineEventOut] = []
        atp_points: list[S.AtpPointOut] = []
        if loc is not None:
            today = local_today(ctx.now, loc, cfg)
            pts = compute_atp(snapshot, plan, locations, ctx.now, cfg).get(loc.id, ())
            atp_points = [S.AtpPointOut(date=p.date, cumulative_supply=p.cumulative_supply,
                                        cumulative_allocated=p.cumulative_allocated, atp=p.atp) for p in pts]
            bal = session.get(InventoryBalance, (sku.id, loc.id))
            if bal:
                events.append(S.TimelineEventOut(date=today, kind="ON_HAND", qty=bal.on_hand - bal.hard_reserved,
                                                 detail=f"{bal.on_hand} on hand, {bal.hard_reserved} released"))
            receipts = session.scalars(select(Receipt).where(
                Receipt.sku_id == sku.id, Receipt.location_id == loc.id)).all()
            for r in receipts:
                if r.status not in ("PLANNED", "IN_TRANSIT"):
                    continue
                exp = local_date(from_db(r.expected_arrival_time), loc, cfg)
                orig = local_date(from_db(r.original_expected_arrival), loc, cfg)
                note = f" (originally {orig.isoformat()})" if exp != orig else ""
                overdue = " - overdue" if exp < today else ""
                events.append(S.TimelineEventOut(date=max(exp, today), kind="RECEIPT", qty=r.quantity,
                                                 ref=r.receipt_number,
                                                 detail=f"{r.receipt_number} {r.status} arriving {exp.isoformat()}{note}{overdue}"))
            numbers = {lp.line_id: lp for lp in plan.lines}
            line_meta = dict(session.execute(
                select(OrderLine.id, Order.order_number).join(Order, Order.id == OrderLine.order_id)
                .where(OrderLine.id.in_(list(numbers) or [0]))).all())
            for lp in plan.lines:
                for p in lp.pegs:
                    if p.location_id != loc.id:
                        continue
                    src = "on-hand" if p.receipt_id is None else next(
                        (r.receipt_number for r in receipts if r.id == p.receipt_id), "inbound")
                    events.append(S.TimelineEventOut(
                        date=p.available_date, kind="DEMAND", qty=p.qty, ref=line_meta.get(lp.line_id),
                        detail=f"{line_meta.get(lp.line_id)} takes {p.qty} from {src}",
                        this_order=lp.line_id in {x.id for x in lines}))
            receipt_ids = [r.id for r in receipts]
            if receipt_ids:
                for h, num in session.execute(
                    select(ReceiptHistory, Receipt.receipt_number).join(Receipt, Receipt.id == ReceiptHistory.receipt_id)
                    .where(ReceiptHistory.receipt_id.in_(receipt_ids)).order_by(ReceiptHistory.id)
                ):
                    at = from_db(h.created_at)
                    change = h.change_type.replace("_", " ").lower()
                    if h.new_expected_arrival and h.old_expected_arrival and h.new_expected_arrival != h.old_expected_arrival:
                        change += (f": arrival {local_date(from_db(h.old_expected_arrival), loc, cfg).isoformat()}"
                                   f" -> {local_date(from_db(h.new_expected_arrival), loc, cfg).isoformat()}")
                    if h.new_status and h.old_status and h.new_status != h.old_status:
                        change += f": {h.old_status} -> {h.new_status}"
                    if h.reason:
                        change += f" ({h.reason})"
                    events.append(S.TimelineEventOut(date=local_date(at, loc, cfg), at=at, kind="HISTORY",
                                                     ref=num, detail=f"{num} {change}"))
            for e in session.scalars(select(InventoryLedger).where(
                    InventoryLedger.sku_id == sku.id, InventoryLedger.location_id == loc.id)
                    .order_by(InventoryLedger.id.desc()).limit(20)):
                at = from_db(e.created_at)
                events.append(S.TimelineEventOut(
                    date=local_date(at, loc, cfg), at=at, kind="LEDGER", qty=e.delta,
                    ref=f"{e.source_type}#{e.source_id}" if e.source_id else e.source_type,
                    detail=f"{e.source_type.lower()} {e.delta:+d} -> {e.on_hand_after} on hand"
                           + (f" ({e.reason})" if e.reason else "")))
        events.sort(key=lambda ev: (ev.date or date.min, KIND_ORDER.get(ev.kind, 9), ev.at or ctx.now))
        sections.append(S.TimelineSectionOut(
            line_id=ln.id, sku_id=sku.id, sku_code=sku.sku_code, location_id=loc.id if loc else None,
            location_code=loc.code if loc else None, atp=atp_points, events=events))
    return sections


# --------------------------------------------------------------------------- dry-run support


def plan_snapshot(session: Session, sku_ids: set[int]) -> dict[int, dict]:
    if not sku_ids:
        return {}
    rows = session.execute(
        select(OrderLine, Order.order_number).join(Order, Order.id == OrderLine.order_id)
        .where(OrderLine.sku_id.in_(sku_ids), or_(OrderLine.plan_version.is_not(None),
                                                 and_(OrderLine.deleted_at.is_(None), OrderLine.open_qty > 0)))
        .execution_options(populate_existing=True)
    ).all()
    return {
        ln.id: {
            "order_id": ln.order_id, "order_number": num, "sku_id": ln.sku_id,
            "planned_location_id": ln.planned_location_id, "allocated_qty": ln.allocated_qty,
            "pegged_qty": ln.pegged_qty, "short_qty": ln.short_qty, "promised_date": ln.promised_date,
            "promise_basis": ln.promise_basis, "promise_reason": ln.promise_reason,
            "override_date": ln.override_date, "qty": ln.qty, "open_qty": ln.open_qty,
        }
        for ln, num in rows
    }

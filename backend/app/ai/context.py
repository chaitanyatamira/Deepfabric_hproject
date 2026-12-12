"""Grounding facts for the model, read from the database (RULES 11).

The model only knows what these functions return. Every fact is copied from the same rows the
API serves, so anything the model says can be checked against them. Times are shown in the
location's local zone, the way a planner reads them.
"""
from __future__ import annotations

import re
from collections import defaultdict
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import (
    Allocation,
    AuditLog,
    ExceptionRow,
    InventoryBalance,
    LocationRow,
    Order,
    OrderLine,
    Receipt,
    ReceiptHistory,
    Sku,
)
from app.db.timeutil import from_db
from app.services.context import RequestContext
from app.services.errors import NotFound

OPEN_RECEIPT = ("PLANNED", "IN_TRANSIT")
PLANNED_ORDER = ("CONFIRMED", "FULFILLING")
MAX_NOTE_ORDERS = 300
MAX_NOTE_RECEIPTS = 300

# Anything that looks like a business identifier: PO-BRK-1001, SO-1003, PUN-01, BRK-100.
IDENT = re.compile(r"\b[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+\b")


class Lookup:
    """Master data needed to render facts: location codes and zones, SKU codes."""

    def __init__(self, session: Session, ctx: RequestContext):
        self.ctx = ctx
        self.locations = {r.id: r for r in session.scalars(select(LocationRow))}
        self.skus = {r.id: r for r in session.scalars(select(Sku))}

    def tz(self, location_id: int | None) -> ZoneInfo:
        loc = self.locations.get(location_id) if location_id else None
        return ZoneInfo((loc.timezone if loc else None) or self.ctx.settings.default_tz)

    def loc(self, location_id: int | None) -> str | None:
        return self.locations[location_id].code if location_id in self.locations else None

    def sku(self, sku_id: int | None) -> str | None:
        return self.skus[sku_id].sku_code if sku_id in self.skus else None

    def local(self, value: datetime | None, location_id: int | None) -> str | None:
        """'2026-12-14 10:00 America/New_York' for a stored (naive UTC) time."""
        if value is None:
            return None
        tz = self.tz(location_id)
        return f"{from_db(value).astimezone(tz):%Y-%m-%d %H:%M} {tz.key}"

    def today(self) -> dict[str, str]:
        out = {"UTC": self.ctx.now.date().isoformat()}
        for loc in self.locations.values():
            out[loc.code] = self.ctx.now.astimezone(self.tz(loc.id)).date().isoformat()
        return out

    def location_facts(self) -> list[dict[str, Any]]:
        return [{"code": r.code, "name": r.name, "timezone": r.timezone or self.ctx.settings.default_tz,
                 "handling_days": r.handling_days, "active": bool(r.is_active)}
                for r in sorted(self.locations.values(), key=lambda r: r.code)]


def _date(d) -> str | None:
    return d.isoformat() if d else None


def receipt_fact(lk: Lookup, r: Receipt, *, history: list[ReceiptHistory] | None = None) -> dict[str, Any]:
    fact = {
        "receipt_number": r.receipt_number, "status": r.status, "sku": lk.sku(r.sku_id),
        "location": lk.loc(r.location_id), "quantity": r.quantity,
        "expected_arrival": lk.local(r.expected_arrival_time, r.location_id),
        "original_expected_arrival": lk.local(r.original_expected_arrival, r.location_id),
        "overdue": r.status in OPEN_RECEIPT and from_db(r.expected_arrival_time) < lk.ctx.now,
    }
    if r.received_at:
        fact |= {"received_qty": r.received_qty, "received_at": lk.local(r.received_at, r.location_id)}
    if r.status == "CANCELED":
        fact["cancel_reason"] = r.cancel_reason
    if history:
        fact["history"] = [
            {k: v for k, v in {
                "when": lk.local(h.created_at, r.location_id), "change": h.change_type,
                "old_arrival": lk.local(h.old_expected_arrival, r.location_id),
                "new_arrival": lk.local(h.new_expected_arrival, r.location_id),
                "old_quantity": h.old_quantity, "new_quantity": h.new_quantity,
                "old_status": h.old_status, "new_status": h.new_status, "reason": h.reason,
            }.items() if v is not None}
            for h in history
        ]
    return fact


def line_fact(lk: Lookup, ln: OrderLine, pegs: list[Allocation], receipt_numbers: dict[int, str]) -> dict[str, Any]:
    fact = {
        "line_no": ln.line_no, "sku": lk.sku(ln.sku_id), "qty": ln.qty, "open_qty": ln.open_qty,
        "released_qty": ln.released_qty, "shipped_qty": ln.shipped_qty,
        "preferred_location": lk.loc(ln.preferred_location_id),
        "planned_location": lk.loc(ln.planned_location_id),
        "allocated_from_on_hand": ln.allocated_qty, "pegged_to_inbound": ln.pegged_qty, "short": ln.short_qty,
        "promised_date": _date(ln.promised_date), "promise_basis": ln.promise_basis,
        "promise_reason": ln.promise_reason,
    }
    if ln.override_date:
        fact |= {"override_date": _date(ln.override_date), "override_reason": ln.override_reason}
    if pegs:
        fact["supply"] = [
            {"from": receipt_numbers.get(p.receipt_id, "?") if p.receipt_id else "on-hand",
             "location": lk.loc(p.location_id), "qty": p.qty, "available_date": _date(p.available_date)}
            for p in sorted(pegs, key=lambda p: (p.available_date, p.source_key))
        ]
    return fact


def _pegs(session: Session, order_ids: list[int]) -> tuple[dict[int, list[Allocation]], set[int]]:
    pegs: dict[int, list[Allocation]] = defaultdict(list)
    for a in session.scalars(select(Allocation).where(Allocation.order_id.in_(order_ids))):
        pegs[a.order_line_id].append(a)
    rids = {a.receipt_id for ps in pegs.values() for a in ps if a.receipt_id}
    return pegs, rids


# --------------------------------------------------------------------------- exception summary


def order_context(session: Session, ctx: RequestContext, order_id: int) -> dict[str, Any]:
    """Everything a planner would look at to explain one order's exceptions."""
    o = session.get(Order, order_id)
    if o is None:
        raise NotFound(f"order {order_id} not found")
    lk = Lookup(session, ctx)
    lines = list(session.scalars(select(OrderLine).where(OrderLine.order_id == order_id,
                                                         OrderLine.deleted_at.is_(None))
                                 .order_by(OrderLine.line_no)))
    line_no = {ln.id: ln.line_no for ln in lines}
    pegs, rids = _pegs(session, [order_id])
    excs = list(session.scalars(select(ExceptionRow).where(ExceptionRow.order_id == order_id)
                                .order_by(ExceptionRow.status == "RESOLVED", ExceptionRow.severity.desc(),
                                          ExceptionRow.id)))
    rids |= {e.receipt_id for e in excs if e.receipt_id}
    receipts = {r.id: r for r in session.scalars(select(Receipt).where(Receipt.id.in_(rids)))} if rids else {}
    history: dict[int, list[ReceiptHistory]] = defaultdict(list)
    if rids:
        for h in session.scalars(select(ReceiptHistory).where(ReceiptHistory.receipt_id.in_(rids))
                                 .order_by(ReceiptHistory.id)):
            history[h.receipt_id].append(h)
    numbers = {rid: r.receipt_number for rid, r in receipts.items()}

    sku_ids = sorted({ln.sku_id for ln in lines})
    supply = []
    for sku_id in sku_ids:
        balances = session.scalars(select(InventoryBalance).where(InventoryBalance.sku_id == sku_id)).all()
        inbound = session.scalars(select(Receipt).where(Receipt.sku_id == sku_id, Receipt.status.in_(OPEN_RECEIPT))
                                  .order_by(Receipt.expected_arrival_time)).all()
        sku = lk.skus[sku_id]
        supply.append({
            "sku": sku.sku_code, "name": sku.name, "lead_time_days": sku.lead_time_days,
            "on_hand_by_location": [
                {"location": lk.loc(b.location_id), "on_hand": b.on_hand, "released_not_shipped": b.hard_reserved}
                for b in sorted(balances, key=lambda b: b.location_id) if b.on_hand or b.hard_reserved],
            "open_inbound": [receipt_fact(lk, r) for r in inbound],
        })

    audit = session.scalars(select(AuditLog).where(AuditLog.order_id == order_id)
                            .order_by(AuditLog.id.desc()).limit(20)).all()
    return {
        "today_by_location": lk.today(),
        "locations": lk.location_facts(),
        "order": {
            "order_number": o.order_number, "customer": o.customer_name, "priority": o.priority,
            "status": o.status, "requested_ship_date": _date(o.requested_ship_date),
            "promised_date": _date(o.promised_date), "preferred_location": lk.loc(o.preferred_location_id),
            "risk_score": o.risk_score,
            "lines": [line_fact(lk, ln, pegs[ln.id], numbers) for ln in lines],
        },
        "exceptions": [
            {"type": e.type, "line_no": line_no.get(e.order_line_id), "severity": e.severity, "status": e.status,
             "receipt": numbers.get(e.receipt_id) if e.receipt_id else None, "details": e.details,
             "first_detected": lk.local(e.first_detected_at, None),
             "acknowledged_note": e.ack_note, "resolution": e.resolution}
            for e in excs
        ],
        "related_receipts": [receipt_fact(lk, receipts[rid], history=history[rid]) for rid in sorted(receipts)],
        "supply_by_sku": supply,
        "recent_activity": [
            {"when": lk.local(a.occurred_at, None), "action": a.action, "actor": a.actor_type, "reason": a.reason}
            for a in reversed(audit)
        ],
    }


# --------------------------------------------------------------------------- note interpretation


def note_context(session: Session, ctx: RequestContext, note: str, order_id: int | None) -> dict[str, Any]:
    """Open receipts and planned orders the note could be talking about.

    With many orders, keep the ones the note names plus the ones that depend on receipts it names,
    then the riskiest, up to MAX_NOTE_ORDERS.
    """
    lk = Lookup(session, ctx)
    receipts = list(session.scalars(select(Receipt).where(Receipt.status.in_(OPEN_RECEIPT))
                                    .order_by(Receipt.expected_arrival_time).limit(MAX_NOTE_RECEIPTS)))
    numbers = {r.id: r.receipt_number for r in receipts}

    mentioned = {m.upper() for m in IDENT.findall(note.upper())}
    named_receipts = {r.id for r in receipts if r.receipt_number.upper() in mentioned}
    orders = list(session.scalars(select(Order).where(Order.status.in_(PLANNED_ORDER)).order_by(Order.risk_score.desc(), Order.order_number)))
    if len(orders) > MAX_NOTE_ORDERS:
        dependent = set(session.scalars(select(Allocation.order_id).where(
            Allocation.receipt_id.in_(named_receipts)))) if named_receipts else set()
        first = [o for o in orders if o.order_number.upper() in mentioned or o.id in dependent or o.id == order_id]
        rest = [o for o in orders if o not in first]
        orders = (first + rest)[:MAX_NOTE_ORDERS]
    elif order_id is not None and not any(o.id == order_id for o in orders):
        extra = session.get(Order, order_id)
        if extra is not None:
            orders.append(extra)

    ids = [o.id for o in orders]
    lines: dict[int, list[OrderLine]] = defaultdict(list)
    pegs, _ = _pegs(session, ids) if ids else ({}, set())
    if ids:
        for ln in session.scalars(select(OrderLine).where(OrderLine.order_id.in_(ids), OrderLine.deleted_at.is_(None))
                                  .order_by(OrderLine.order_id, OrderLine.line_no)):
            lines[ln.order_id].append(ln)
    focus = session.get(Order, order_id) if order_id else None
    return {
        "today_by_location": lk.today(),
        "locations": lk.location_facts(),
        "focus_order": focus.order_number if focus else None,
        "open_receipts": [receipt_fact(lk, r) for r in receipts],
        "planned_orders": [
            {"order_number": o.order_number, "customer": o.customer_name, "priority": o.priority, "status": o.status,
             "requested_ship_date": _date(o.requested_ship_date),
             "lines": [line_fact(lk, ln, pegs.get(ln.id, []), numbers) for ln in lines[o.id]]}
            for o in orders
        ],
    }


def known_identifiers(context: dict[str, Any]) -> set[str]:
    """Every identifier present in a context, for the grounding check."""
    found: set[str] = set()

    def walk(v: Any) -> None:
        if isinstance(v, dict):
            for x in v.values():
                walk(x)
        elif isinstance(v, list):
            for x in v:
                walk(x)
        elif isinstance(v, str):
            found.update(IDENT.findall(v.upper()))
    walk(context)
    return found


def unverified_identifiers(text: str, context: dict[str, Any]) -> list[str]:
    """Identifiers in the model's text that appear nowhere in what it was given."""
    known = known_identifiers(context)
    return sorted({m for m in IDENT.findall(text.upper()) if m not in known})

"""Demo data that exercises every planning scenario in RULES.md.

    python -m app.seed            # refuses if the database already has orders
    python -m app.seed --reset    # wipes every table first (dev only!)
    python -m app.seed --reset --as-of 2026-12-10T15:00:00Z   # a fixed "now", for reproducible data

The data is not inserted directly. It is played as a story through the same service layer the API uses, with a
simulated clock that starts ten days ago and ends now. Promises, allocations, exceptions, receipt history and the
audit log are therefore exactly what the real system would have produced, including the events that only happen
over time (a promise that slipped, a receipt that became overdue, a partly shipped order).

Every date is relative to the moment you run it, so the scenarios stay meaningful whenever you seed.
The seed is deterministic: the same run day gives the same data.

See docs/SEED.md for the catalogue of scenarios and where to look for each one in the UI.
"""
from __future__ import annotations

import argparse
import random
import sys
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from typing import Callable, TypeVar
from zoneinfo import ZoneInfo

from sqlalchemy import select, text
from sqlalchemy.orm import Session, sessionmaker

from app.api.deps import hash_token
from app.config import get_settings
from app.db.models import ExceptionRow, Order, OrderLine, Receipt, Sku, User
from app.db.session import make_engine, make_session_factory
from app.services import catalog, inventory, planner
from app.services import orders as order_svc
from app.services import receipts as receipt_svc
from app.services.context import RequestContext
from app.services.locking import lock_skus
from app.services.planning import recompute_skus
from app.services.tx import run_in_transaction

T = TypeVar("T")

DEV_TOKEN = "dev-planner-token"
TABLES = [
    "ai_interactions", "idempotency_keys", "audit_log", "exceptions", "allocations", "shipments",
    "order_lines", "orders", "receipt_history", "receipts", "inventory_ledger", "inventory_balances",
    "skus", "customers", "locations", "users",
]

LOCATIONS = [
    # code, name, timezone, handling_days, active
    # An automotive spare-parts distributor in India. All sites share IST, so the multi-timezone rules are
    # covered by the engine and integration tests rather than by this data.
    ("MH-01", "Pune DC (Chakan)", "Asia/Kolkata", 0, True),
    ("TN-01", "Chennai DC (Sriperumbudur)", "Asia/Kolkata", 1, True),
    ("DL-01", "Delhi NCR DC (Manesar)", "Asia/Kolkata", 0, True),
    ("WB-01", "Kolkata overflow (closed)", "Asia/Kolkata", 0, False),
]

MAIN_SITE = "MH-01"  # its local date is the business "today" for requested and override dates

SKUS = [
    # code, name, uom, lead_time_days
    ("BRK-100", "Brake pad set, front", "set", 7),
    ("ALT-200", "Alternator 90A", "ea", 28),
    ("O2S-300", "Oxygen sensor kit", "kit", None),
    ("WHN-400", "Engine wiring harness", "ea", None),
    ("ECU-500", "Engine control unit (imported)", "ea", 21),
    ("TCV-600", "Turbocharger (supplier exited)", "ea", None),
    ("WPM-700", "Water pump assembly", "ea", 30),
    ("SHK-800", "Shock absorber, rear", "ea", None),
    ("OFL-900", "Oil filter", "ea", None),
    ("GSK-010", "Cylinder head gasket, old model (discontinued)", "ea", None),
]

CUSTOMERS = [
    # name, preferred location code
    ("Sai Motors Pune", "MH-01"),
    ("Coastal Auto Care", None),
    ("Shree Ganesh Auto Parts", "TN-01"),
    ("Highway Fleet Services", None),
    ("Metro Ambulance Fleet", "MH-01"),
    ("Capital Motors Gurugram", "DL-01"),
    ("Deccan Transport Co.", None),
    ("Lakshmi Auto Garage", None),
]


# --------------------------------------------------------------------------------------------- clock & ids


@dataclass
class Story:
    factory: sessionmaker[Session]
    t0: datetime  # "now": the end of the story
    actor_id: int = 0
    step: int = 0
    loc: dict[str, int] = field(default_factory=dict)
    loc_tz: dict[str, ZoneInfo] = field(default_factory=dict)
    sku: dict[str, int] = field(default_factory=dict)
    cust: dict[str, int] = field(default_factory=dict)
    receipt: dict[str, int] = field(default_factory=dict)
    order: dict[str, int] = field(default_factory=dict)

    def clock(self, day: int) -> datetime:
        """A moment on story day `day` (0 = today, -3 = three days ago). Strictly increasing per call within a day,
        and never later than t0, so confirmation order (a ranking tie-break) follows the script."""
        self.step += 1
        return self.t0 + timedelta(days=day) - timedelta(hours=2) + timedelta(seconds=self.step)

    def run(self, day: int, work: Callable[[Session, RequestContext], T], *, system: bool = False) -> T:
        ctx = RequestContext(actor_id=None if system else self.actor_id, now=self.clock(day))
        return run_in_transaction(self.factory, lambda s: work(s, ctx))

    def today(self, offset: int = 0) -> date:
        """The business date at the main site (local, not UTC), `offset` days from today. Requested and override
        dates are compared with local promise dates, so using the UTC date would shift them by a day whenever
        UTC and the site's timezone are on different calendar days (e.g. evenings UTC for IST)."""
        tz = self.loc_tz.get(MAIN_SITE, UTC)
        return self.t0.astimezone(tz).date() + timedelta(days=offset)

    def arrival(self, loc_code: str, day: int, hour: int = 10) -> datetime:
        """A UTC instant at `hour` local time at the location, `day` days from today."""
        tz = self.loc_tz[loc_code]
        local_today = self.t0.astimezone(tz).date()
        return datetime.combine(local_today + timedelta(days=day), time(hour), tz).astimezone(UTC)


# --------------------------------------------------------------------------------------------- helpers


def _line_ids(s: Session, order_id: int) -> list[int]:
    return list(s.scalars(select(OrderLine.id).where(OrderLine.order_id == order_id).order_by(OrderLine.line_no)))


def _version(s: Session, order_id: int) -> int:
    return s.get(Order, order_id).version


def order(st: Story, day: int, number: str, customer: str, lines: list[tuple[str, int] | tuple[str, int, str]], *,
          priority: str = "MED", requested: int | None = None, preferred: str | None = None, confirm: bool = True) -> int:
    """Create (and by default confirm) one order on story day `day`. `requested` is days from today."""
    def work(s: Session, ctx: RequestContext) -> int:
        new_lines = [
            order_svc.NewLine(st.sku[ln[0]], ln[1], st.loc[ln[2]] if len(ln) > 2 else None)  # type: ignore[misc]
            for ln in lines
        ]
        (o,) = order_svc.bulk_create_orders(s, ctx, [order_svc.NewOrder(
            order_number=number,
            customer_name=customer,
            customer_id=st.cust.get(customer),
            lines=new_lines,
            priority=priority,
            requested_ship_date=st.today(requested) if requested is not None else None,
            preferred_location_id=st.loc[preferred] if preferred else None,
            confirm=confirm,
        )])
        return o.id
    st.order[number] = st.run(day, work)
    return st.order[number]


def receipt(st: Story, day: int, number: str, sku: str, loc: str, qty: int, arrives: int, *, in_transit: bool = False) -> int:
    def work(s: Session, ctx: RequestContext) -> int:
        r = receipt_svc.create_receipt(s, ctx, receipt_svc.NewReceipt(
            number, st.sku[sku], st.loc[loc], qty, st.arrival(loc, arrives), "IN_TRANSIT" if in_transit else "PLANNED"))
        return r.id
    st.receipt[number] = st.run(day, work)
    return st.receipt[number]


def stock(st: Story, day: int, sku: str, loc: str, delta: int, reason: str) -> None:
    st.run(day, lambda s, ctx: inventory.adjust(
        s, ctx, sku_id=st.sku[sku], location_id=st.loc[loc], delta=delta, reason=reason))


def release_and_ship(st: Story, day: int, number: str, line_index: int, qty: int, *, ship: bool = True) -> None:
    oid = st.order[number]

    def work(s: Session, ctx: RequestContext) -> None:
        line_id = _line_ids(s, oid)[line_index]
        sh = order_svc.release_line(s, ctx, oid, line_id, qty=qty, reason="Pick wave")
        if ship:
            s.flush()
            order_svc.ship_shipment(s, ctx, sh.id)
    st.run(day, work)


def exception_id(st: Story, number: str, type_: str) -> int | None:
    def work(s: Session, _ctx: RequestContext) -> int | None:
        return s.scalar(
            select(ExceptionRow.id)
            .where(ExceptionRow.order_id == st.order[number], ExceptionRow.type == type_, ExceptionRow.status != "RESOLVED")
            .order_by(ExceptionRow.id)
            .limit(1)
        )
    return st.run(0, work)


# --------------------------------------------------------------------------------------------- the story


def build(st: Story) -> None:
    rng = random.Random(20261210)

    # ---------------------------------------------------------------- D-10: master data and opening stock
    def masters(s: Session, ctx: RequestContext) -> None:
        for code, name, tz, handling, active in LOCATIONS:
            row = catalog.create_location(s, ctx, code=code, name=name, timezone=tz, handling_days=handling, is_active=True)
            st.loc[code], st.loc_tz[code] = row.id, ZoneInfo(tz)
        for code, name, uom, lead in SKUS:
            st.sku[code] = catalog.create_sku(s, ctx, sku_code=code, name=name, uom=uom, lead_time_days=lead).id
        for name, pref in CUSTOMERS:
            st.cust[name] = catalog.create_customer(s, ctx, name=name, preferred_location_id=st.loc[pref] if pref else None).id
    st.run(-10, masters)

    opening = [
        ("BRK-100", "MH-01", 400), ("BRK-100", "TN-01", 300), ("BRK-100", "DL-01", 150),
        ("ALT-200", "MH-01", 40),
        ("WHN-400", "MH-01", 20),
        ("SHK-800", "TN-01", 200),
        ("OFL-900", "MH-01", 10),
        ("O2S-300", "TN-01", 5),
        ("GSK-010", "WB-01", 25),
    ]
    for sku, loc, qty in opening:
        stock(st, -10, sku, loc, qty, "Opening balance from WMS cutover")

    # Receipts on the books at the start. Arrivals are days from TODAY.
    receipt(st, -10, "PO-BRK-1001", "BRK-100", "MH-01", 200, -6, in_transit=True)  # received on D-6
    receipt(st, -10, "PO-BRK-1003", "BRK-100", "DL-01", 100, -5, in_transit=True)  # received short on D-5
    receipt(st, -10, "PO-BRK-1002", "BRK-100", "TN-01", 300, 15)
    receipt(st, -10, "PO-ALT-2001", "ALT-200", "MH-01", 100, 5, in_transit=True)
    receipt(st, -10, "PO-ALT-2002", "ALT-200", "MH-01", 60, 12)
    receipt(st, -10, "PO-O2S-3001", "O2S-300", "MH-01", 80, 2, in_transit=True)  # supplier delays it on D-3
    receipt(st, -10, "PO-WHN-4001", "WHN-400", "MH-01", 100, -2, in_transit=True)  # never arrives: overdue
    receipt(st, -10, "PO-WPM-7001", "WPM-700", "TN-01", 50, 4)  # canceled on D-2
    receipt(st, -10, "PO-WPM-7002", "WPM-700", "TN-01", 40, 20)
    receipt(st, -10, "PO-SHK-8001", "SHK-800", "MH-01", 50, 10)
    receipt(st, -10, "PO-OFL-9001", "OFL-900", "MH-01", 100, 8)
    receipt(st, -10, "PO-GSK-0101", "GSK-010", "MH-01", 30, 25)  # becomes stranded when the SKU is discontinued

    # The overflow site closes: its stock stays visible but no new allocation goes there.
    def close_oh(s: Session, ctx: RequestContext) -> None:
        catalog.update_location(s, ctx, st.loc["WB-01"], expected_version=1, is_active=False)
    st.run(-10, close_oh)

    # ---------------------------------------------------------------- D-9..D-7: the first wave of orders
    # S1 Happy path: fully on hand, shipped in full (SHIPPED).
    order(st, -9, "SO-1001", "Sai Motors Pune", [("BRK-100", 40)], priority="MED", requested=-4, preferred="MH-01")
    # S2 Two lines from different locations, then partly shipped (FULFILLING with a released, unshipped shipment).
    order(st, -9, "SO-1002", "Shree Ganesh Auto Parts", [("BRK-100", 60, "TN-01"), ("SHK-800", 25, "TN-01")],
          priority="HIGH", requested=1)
    # S3 ALT contention: HIGH takes the on-hand stock first.
    order(st, -9, "SO-1003", "Metro Ambulance Fleet", [("ALT-200", 30)], priority="HIGH", requested=3)
    # S4 ALT: MED order spans on hand + PO-ALT-2001 (INBOUND, BACKORDERED). Slips on D-1 when SO-1040 arrives.
    order(st, -8, "SO-1004", "Coastal Auto Care", [("ALT-200", 50)], priority="MED", requested=7)
    # S5 ALT: LOW order covered by the second receipt (INBOUND, later date).
    order(st, -8, "SO-1005", "Lakshmi Auto Garage", [("ALT-200", 70)], priority="LOW", requested=20)
    # S6 O2S: depends on PO-O2S-3001; requested before the delayed ETA (INBOUND_DELAYED, PROMISE_SLIPPED, LATE_VS_REQUESTED).
    order(st, -8, "SO-1006", "Capital Motors Gurugram", [("O2S-300", 40)], priority="MED", requested=4, preferred="MH-01")
    # S7 O2S HIGH: 5 on hand at TN is not enough; the rest waits on the delayed inbound (HIGH_PRI_NOT_ON_HAND).
    order(st, -8, "SO-1007", "Metro Ambulance Fleet", [("O2S-300", 30, "MH-01")], priority="HIGH", requested=5)
    # S8 WHN HIGH: 20 on hand + 40 from an overdue receipt (RECEIPT_OVERDUE, INBOUND_DELAYED, HIGH_PRI_NOT_ON_HAND).
    order(st, -7, "SO-1008", "Deccan Transport Co.", [("WHN-400", 60)], priority="HIGH", requested=1)
    # S9 ECU: no stock or inbound, lead time 21d (ESTIMATED_LEAD_TIME) and late vs requested.
    order(st, -7, "SO-1009", "Capital Motors Gurugram", [("ECU-500", 12)], priority="MED", requested=10, preferred="DL-01")
    # S10 TCV: no supply and no lead time (UNPROMISABLE). HIGH, so also HIGH_PRI_NOT_ON_HAND.
    order(st, -7, "SO-1010", "Highway Fleet Services", [("TCV-600", 25)], priority="HIGH", requested=6)
    # S11 WPM: pegged to PO-WPM-7001, which is canceled on D-2 (INBOUND_CANCELED, PROMISE_SLIPPED).
    order(st, -7, "SO-1011", "Shree Ganesh Auto Parts", [("WPM-700", 30)], priority="MED", requested=8)
    # S12 WPM: 60 > all inbound (90 - 30 above, then 40 after the cancel) -> part estimated from lead time.
    order(st, -7, "SO-1012", "Deccan Transport Co.", [("WPM-700", 45)], priority="LOW")
    # S13 SHK: customer wants MH; MH only has a receipt in 10 days, TN has 200 today (BACKORDERED with alternatives).
    order(st, -7, "SO-1013", "Sai Motors Pune", [("SHK-800", 30)], priority="MED", requested=4, preferred="MH-01")
    # S14 OFL: 10 on hand + receipt in 8 days; planner overrides to an earlier date (OVERRIDE_UNSUPPORTED).
    order(st, -6, "SO-1014", "Coastal Auto Care", [("OFL-900", 40)], priority="MED", requested=3)
    # S15 OFL: override LATER than computed, a supported customer-requested hold (no exception).
    order(st, -6, "SO-1015", "Lakshmi Auto Garage", [("OFL-900", 5)], priority="LOW", requested=16)
    # S16 Mixed order, several SKUs and bases on one order: header promise is the latest line.
    order(st, -6, "SO-1016", "Highway Fleet Services",
          [("BRK-100", 20), ("ALT-200", 10), ("ECU-500", 4)], priority="LOW", requested=14)
    # S17 To be canceled on D0 (releases its BRK stock).
    order(st, -6, "SO-1017", "Deccan Transport Co.", [("BRK-100", 35)], priority="LOW", requested=9)
    # S18 Requested date already passed but only promised today (LATE_VS_REQUESTED on an on-hand order).
    order(st, -6, "SO-1018", "Coastal Auto Care", [("WHN-400", 5)], priority="LOW", requested=-1)

    # ---------------------------------------------------------------- D-6..D-5: supply arrives
    st.run(-6, lambda s, ctx: receipt_svc.receive_receipt(s, ctx, st.receipt["PO-BRK-1001"]))
    st.run(-5, lambda s, ctx: receipt_svc.receive_receipt(s, ctx, st.receipt["PO-BRK-1003"], received_qty=90))
    # A duplicate receive (e.g. scanner retry) is a no-op: idempotent.
    st.run(-5, lambda s, ctx: receipt_svc.receive_receipt(s, ctx, st.receipt["PO-BRK-1003"], received_qty=90))
    release_and_ship(st, -5, "SO-1001", 0, 40)

    # ---------------------------------------------------------------- filler: steady BRK-100 business
    customers = [c for c, _ in CUSTOMERS]
    for i in range(24):
        day = -9 + i * 9 // 24
        number = f"SO-{1100 + i}"
        pri = rng.choices(["LOW", "MED", "HIGH"], weights=[3, 5, 2])[0]
        qty = rng.randrange(5, 35, 5)
        loc = rng.choice([None, None, "MH-01", "TN-01", "DL-01"])
        req = rng.randint(1, 14)
        order(st, day, number, rng.choice(customers), [("BRK-100", qty, loc) if loc else ("BRK-100", qty)],
              priority=pri, requested=req)
        if i % 6 == 0:  # some are already gone
            release_and_ship(st, min(day + 1, 0), number, 0, qty)

    # ---------------------------------------------------------------- D-3: supplier pushes the O2S ETA (system feed)
    def sns_delay(s: Session, ctx: RequestContext) -> None:
        receipt_svc.apply_external_eta(s, ctx, st.receipt["PO-O2S-3001"], expected_arrival=st.arrival("MH-01", 9),
                                       source_updated_at=ctx.now)
    st.run(-3, sns_delay, system=True)

    # Planner expedites the long-dated ALT receipt a little.
    def gad_expedite(s: Session, ctx: RequestContext) -> None:
        r = s.get(Receipt, st.receipt["PO-ALT-2002"])
        receipt_svc.expedite_receipt(s, ctx, r.id, new_arrival=st.arrival("MH-01", 10),
                                     reason="Paid for air freight on half the PO", expected_version=r.version)
    st.run(-3, gad_expedite)

    # ---------------------------------------------------------------- D-2: WPM supplier cancels
    def pmp_cancel(s: Session, ctx: RequestContext) -> None:
        receipt_svc.cancel_receipt(s, ctx, st.receipt["PO-WPM-7001"], reason="Supplier capacity shortfall; PO withdrawn")
    st.run(-2, pmp_cancel)

    # ---------------------------------------------------------------- D-1: priority contention and planner actions
    # S19 A new HIGH ALT order outranks SO-1004 and SO-1005: SO-1004 moves from PO-ALT-2001 to the later
    # PO-ALT-2002 and SO-1005 falls back to the 28-day lead time (both PROMISE_SLIPPED).
    order(st, -1, "SO-1040", "Metro Ambulance Fleet", [("ALT-200", 70)], priority="HIGH", requested=2)

    # SO-1002 starts shipping: line 1 shipped in part, line 2 released and waiting for the truck.
    release_and_ship(st, -1, "SO-1002", 0, 40)
    release_and_ship(st, -1, "SO-1002", 1, 25, ship=False)

    def overrides(s: Session, ctx: RequestContext) -> None:
        oid = st.order["SO-1014"]
        planner.override_promise(s, ctx, oid, _line_ids(s, oid)[0], override_date=st.today(4),
                                 reason="Sales committed this date to the customer", expected_version=_version(s, oid))
        oid = st.order["SO-1015"]
        planner.override_promise(s, ctx, oid, _line_ids(s, oid)[0], override_date=st.today(14),
                                 reason="Customer asked us to hold until their site is ready", expected_version=_version(s, oid))
    st.run(-1, overrides)

    stock(st, -1, "BRK-100", "MH-01", -5, "Cycle count: 5 units damaged")

    # ---------------------------------------------------------------- D0: today
    # Overnight replan of every SKU: picks up what only the passage of time changed, such as
    # PO-WHN-4001 becoming overdue. Anything that slips only because a day passed is not reported.
    def nightly(s: Session, ctx: RequestContext) -> None:
        ids = sorted(st.sku.values())
        lock_skus(s, ids)
        recompute_skus(s, ctx, ids)
    st.run(0, nightly, system=True)

    # S20 Customer withdrew.
    def cancel_1017(s: Session, ctx: RequestContext) -> None:
        oid = st.order["SO-1017"]
        order_svc.cancel_order(s, ctx, oid, reason="Customer withdrew the PO", expected_version=_version(s, oid))
    st.run(0, cancel_1017)

    # S21 Drafts: not planned, hold no stock.
    order(st, 0, "SO-1050", "Metro Ambulance Fleet", [("ALT-200", 20), ("O2S-300", 10)], priority="HIGH", requested=6, confirm=False)
    order(st, 0, "SO-1051", "Lakshmi Auto Garage", [("BRK-100", 15)], priority="LOW", confirm=False)

    # Exception workflow states: one acknowledged, one resolved.
    ack = exception_id(st, "SO-1008", "RECEIPT_OVERDUE")
    if ack:
        st.run(0, lambda s, ctx: planner.acknowledge_exception(s, ctx, ack, note="Chasing carrier; ETA tomorrow AM"))
    # SO-1004's slip was a priority bump the customer has accepted: resolved by the planner.
    resolved = exception_id(st, "SO-1004", "PROMISE_SLIPPED")
    if resolved:
        st.run(0, lambda s, ctx: planner.resolve_exception(s, ctx, resolved, note="Customer informed; new date accepted"))

    # Discontinue the legacy SKU (inactive SKUs keep their history but take no new orders).
    def discontinue(s: Session, ctx: RequestContext) -> None:
        sku = s.get(Sku, st.sku["GSK-010"])
        catalog.update_sku(s, ctx, sku.id, expected_version=sku.version, is_active=False)
    st.run(0, discontinue)

    # Final replan at exactly "now", so dates reflect each location's local today at the moment of seeding.
    run_in_transaction(st.factory, lambda s: nightly(s, RequestContext(actor_id=None, now=st.t0)))



# --------------------------------------------------------------------------------------------- entry point


def reset(factory: sessionmaker[Session]) -> None:
    with factory.begin() as s:
        s.execute(text("SET FOREIGN_KEY_CHECKS = 0"))
        for t in TABLES:
            s.execute(text(f"TRUNCATE TABLE {t}"))
        s.execute(text("SET FOREIGN_KEY_CHECKS = 1"))


def ensure_user(factory: sessionmaker[Session]) -> int:
    with factory.begin() as s:
        user = s.scalar(select(User).where(User.username == "planner"))
        if user is None:
            user = User(username="planner", display_name="Demo Planner", role="PLANNER", api_token_hash=hash_token(DEV_TOKEN))
            s.add(user)
            s.flush()
        return user.id


def summarize(factory: sessionmaker[Session]) -> str:
    with factory() as s:
        rows = s.execute(text(
            "SELECT 'orders', COUNT(*) FROM orders UNION ALL SELECT 'order lines', COUNT(*) FROM order_lines "
            "UNION ALL SELECT 'receipts', COUNT(*) FROM receipts UNION ALL SELECT 'shipments', COUNT(*) FROM shipments "
            "UNION ALL SELECT 'active exceptions', COUNT(*) FROM exceptions WHERE status <> 'RESOLVED' "
            "UNION ALL SELECT 'audit entries', COUNT(*) FROM audit_log"
        )).all()
        by_type = s.execute(text(
            "SELECT type, COUNT(*) FROM exceptions WHERE status <> 'RESOLVED' GROUP BY type ORDER BY type"
        )).all()
    out = [f"  {name:<18} {n}" for name, n in rows]
    out.append("  exceptions by type:")
    out += [f"    {t:<22} {n}" for t, n in by_type]
    return "\n".join(out)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m app.seed", description=__doc__.split("\n\n")[0])
    parser.add_argument("--reset", action="store_true", help="truncate every table first (destroys all data)")
    parser.add_argument("--database-url", help="defaults to DATABASE_URL / the docker-compose database")
    parser.add_argument("--as-of", help="ISO-8601 instant to treat as now (default: the current time). The API "
                        "still uses the real clock, so data seeded in the past ages accordingly.")
    args = parser.parse_args(argv)

    url = args.database_url or get_settings().database_url
    factory = make_session_factory(make_engine(url))
    if args.reset:
        reset(factory)
    else:
        with factory() as s:
            if s.scalar(select(Order.id).limit(1)) is not None:
                sys.exit("The database already has orders. Re-run with --reset to wipe it and seed from scratch.")
            if s.scalar(text("SELECT COUNT(*) FROM skus")):
                sys.exit("The database already has SKUs. Re-run with --reset to wipe it and seed from scratch.")

    t0 = datetime.fromisoformat(args.as_of.replace("Z", "+00:00")) if args.as_of else datetime.now(UTC)
    if t0.tzinfo is None:
        sys.exit("--as-of must include a timezone, e.g. 2026-12-10T15:00:00Z")
    st = Story(factory=factory, t0=t0.astimezone(UTC).replace(microsecond=0))
    st.actor_id = ensure_user(factory)
    build(st)
    print(f"Seeded demo data as of {st.t0.isoformat()} (sign in with token '{DEV_TOKEN}'):")
    print(summarize(factory))


if __name__ == "__main__":
    main()

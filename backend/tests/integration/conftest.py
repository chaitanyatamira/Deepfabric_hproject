"""Integration tests against real MySQL (control_tower_test).

Each test starts from empty tables plus a small seed. Every service call goes
through run_in_transaction and commits, just like an API request would, so
row locks, CHECKs and unique keys behave exactly as in production.

If MySQL isn't reachable, these tests are skipped and the engine tests still run.
"""
from __future__ import annotations

import os
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any, TypeVar

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import func, select, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.db.models import (
    AuditLog,
    ExceptionRow,
    InventoryBalance,
    InventoryLedger,
    LocationRow,
    Order,
    OrderLine,
    Shipment,
    Sku,
    User,
)
from app.api.deps import get_now, hash_token
from app.api.main import create_app
from app.config import get_settings
from app.db.session import make_engine, make_session_factory
from app.services import orders as order_svc
from app.services import planning
from app.services import receipts as receipt_svc
from app.services.context import RequestContext
from app.services.locking import lock_skus
from app.services.tx import run_in_transaction

T = TypeVar("T")

BACKEND = Path(__file__).resolve().parents[2]
TEST_URL = os.environ.get("TEST_DATABASE_URL", "mysql+pymysql://tower:tower@127.0.0.1:3306/control_tower_test")

NOW = datetime(2026, 12, 10, 15, 0, tzinfo=UTC)  # 10:00 New York, 09:00 Chicago
TODAY = date(2026, 12, 10)
NJ, TX = 1, 2
TOKEN = "test-token"
SKU_A, SKU_B, SKU_LT = 1, 2, 3  # SKU_LT has a 14-day lead time


def day(n: int) -> date:
    return TODAY + timedelta(days=n)


def at(n: int, hour: int = 15) -> datetime:
    """A UTC instant on day n (15:00 UTC is mid-day in the US)."""
    return datetime.combine(day(n), datetime.min.time(), tzinfo=UTC) + timedelta(hours=hour)


@pytest.fixture(scope="session")
def engine():
    eng = make_engine(TEST_URL)
    try:
        with eng.connect() as conn:
            conn.execute(text("SELECT 1"))
    except OperationalError as exc:
        pytest.skip(f"MySQL test database not reachable ({exc.orig}); run `docker compose up -d`")
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "migrations"))
    old = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = TEST_URL
    try:
        command.upgrade(cfg, "head")
    finally:
        if old is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = old
    yield eng
    eng.dispose()


TABLES = [
    "ai_interactions", "idempotency_keys", "audit_log", "exceptions", "allocations", "shipments",
    "order_lines", "orders", "receipt_history", "receipts", "inventory_ledger", "inventory_balances",
    "skus", "customers", "locations", "users",
]


class World:
    """One test's view of the system. Each call is its own committed transaction."""

    def __init__(self, factory):
        self.factory = factory
        self.now = NOW

    # --- plumbing
    def ctx(self, **kw: Any) -> RequestContext:
        return RequestContext(actor_id=1, now=kw.pop("now", self.now), **kw)

    def tx(self, work: Callable[[Session], T]) -> T:
        return run_in_transaction(self.factory, work)

    def read(self, work: Callable[[Session], T]) -> T:
        with self.factory() as s:
            return work(s)

    # --- seed helpers
    def set_on_hand(self, sku_id: int, location_id: int, qty: int) -> None:
        from app.services import inventory

        def work(s: Session) -> None:
            bal = s.get(InventoryBalance, (sku_id, location_id))
            current = bal.on_hand if bal else 0
            if qty != current:
                inventory.adjust(s, self.ctx(), sku_id=sku_id, location_id=location_id,
                                 delta=qty - current, reason="test seed")
        self.tx(work)

    def receipt(self, number: str, sku_id: int, location_id: int, qty: int, arrives: datetime,
                status: str = "IN_TRANSIT") -> int:
        item = receipt_svc.NewReceipt(number, sku_id, location_id, qty, arrives, status)
        return self.tx(lambda s: receipt_svc.create_receipt(s, self.ctx(), item).id)

    def order(self, number: str, lines: list[tuple[int, int]] | list[order_svc.NewLine], *, priority: str = "MED",
              confirm: bool = True, confirm_at: datetime | None = None, **kw: Any) -> int:
        new_lines = [ln if isinstance(ln, order_svc.NewLine) else order_svc.NewLine(*ln) for ln in lines]
        oid = self.tx(lambda s: order_svc.create_order(
            s, self.ctx(), order_number=number, customer_name="Acme", lines=new_lines, priority=priority, **kw).id)
        if confirm:
            self.tx(lambda s: order_svc.confirm_order(s, self.ctx(now=confirm_at or self.now), oid))
        return oid

    def recompute(self, sku_id: int) -> planning.RecomputeResult:
        def work(s: Session):
            lock_skus(s, [sku_id])
            return planning.recompute_sku(s, self.ctx(), sku_id)
        return self.tx(work)

    # --- reads
    def order_row(self, order_id: int) -> Order:
        return self.read(lambda s: s.get(Order, order_id))

    def lines(self, order_id: int) -> list[OrderLine]:
        return self.read(lambda s: list(s.scalars(
            select(OrderLine).where(OrderLine.order_id == order_id).order_by(OrderLine.line_no))))

    def line(self, order_id: int, line_no: int = 1) -> OrderLine:
        return next(ln for ln in self.lines(order_id) if ln.line_no == line_no)

    def balance(self, sku_id: int, location_id: int) -> InventoryBalance:
        return self.read(lambda s: s.get(InventoryBalance, (sku_id, location_id)))

    def open_exceptions(self, order_id: int | None = None) -> dict[tuple[int, str], ExceptionRow]:
        def work(s: Session):
            q = select(ExceptionRow).where(ExceptionRow.status != "RESOLVED")
            if order_id is not None:
                q = q.where(ExceptionRow.order_id == order_id)
            return {(e.order_line_id, e.type): e for e in s.scalars(q)}
        return self.read(work)

    def open_types(self, order_id: int) -> set[str]:
        return {t for _, t in self.open_exceptions(order_id)}

    def exceptions(self, order_id: int, type_: str) -> list[ExceptionRow]:
        return self.read(lambda s: list(s.scalars(
            select(ExceptionRow).where(ExceptionRow.order_id == order_id, ExceptionRow.type == type_)
            .order_by(ExceptionRow.id))))

    def count(self, model, *where) -> int:
        return self.read(lambda s: s.scalar(select(func.count()).select_from(model).where(*where)))

    def assert_consistent(self) -> None:
        """Cross-table invariants that must hold after any sequence of operations."""
        def work(s: Session):
            for bal in s.scalars(select(InventoryBalance)):
                ledger = s.scalar(select(func.coalesce(func.sum(InventoryLedger.delta), 0)).where(
                    InventoryLedger.sku_id == bal.sku_id, InventoryLedger.location_id == bal.location_id))
                assert bal.on_hand == ledger, f"on_hand != ledger for {bal.sku_id}/{bal.location_id}"
                released = s.scalar(select(func.coalesce(func.sum(Shipment.qty), 0)).where(
                    Shipment.sku_id == bal.sku_id, Shipment.location_id == bal.location_id,
                    Shipment.status == "RELEASED"))
                assert bal.hard_reserved == released, f"hard_reserved != released shipments for {bal.sku_id}"
            for ln in s.scalars(select(OrderLine).where(OrderLine.plan_version.is_not(None))):
                assert ln.allocated_qty + ln.pegged_qty + ln.short_qty == ln.open_qty, f"line {ln.id} plan != open"
        self.read(work)
        for sku_id in (SKU_A, SKU_B, SKU_LT):  # a rerun on settled data must change nothing
            assert self.recompute(sku_id).diff.is_empty


@pytest.fixture
def world(engine) -> World:
    with engine.begin() as conn:
        conn.execute(text("SET FOREIGN_KEY_CHECKS = 0"))
        for t in TABLES:
            conn.execute(text(f"TRUNCATE TABLE {t}"))
        conn.execute(text("SET FOREIGN_KEY_CHECKS = 1"))
    factory = make_session_factory(engine)
    with factory.begin() as s:
        s.add(User(id=1, username="planner", display_name="Planner", api_token_hash=hash_token(TOKEN)))
        s.add(LocationRow(id=NJ, code="NJ-01", name="New Jersey", timezone="America/New_York"))
        s.add(LocationRow(id=TX, code="TX-01", name="Texas", timezone="America/Chicago"))
        s.add(Sku(id=SKU_A, sku_code="SKU-A", name="Widget A"))
        s.add(Sku(id=SKU_B, sku_code="SKU-B", name="Widget B"))
        s.add(Sku(id=SKU_LT, sku_code="SKU-LT", name="Lead-time widget", lead_time_days=14))
    return World(factory)


@pytest.fixture
def client(world):
    """FastAPI TestClient on the test database, authenticated, with the clock pinned to NOW."""
    from fastapi.testclient import TestClient

    app = create_app(settings=get_settings(), session_factory=world.factory)
    app.dependency_overrides[get_now] = lambda: world.now
    with TestClient(app, headers={"Authorization": f"Bearer {TOKEN}"}) as c:
        yield c


__all__ = ["AuditLog", "InventoryLedger", "World", "NJ", "TX", "SKU_A", "SKU_B", "SKU_LT", "NOW", "TODAY", "day", "at"]

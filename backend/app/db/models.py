"""ORM mappings. The migrations are the source of truth for the schema.

These classes only describe columns so the ORM can read and write them.
CHECKs, unique keys and indexes live in the migrations, and
tests/integration/test_models_match_schema.py fails if the two drift apart.

Generated columns are mapped with Computed(), so the ORM never writes them.
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Any

from sqlalchemy import JSON, BigInteger, Boolean, Computed, Date, FetchedValue, ForeignKey, Integer, SmallInteger, String, Text, text
from sqlalchemy.dialects.mysql import DATETIME, MEDIUMTEXT
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

DT = DATETIME(fsp=6)
NOW = text("CURRENT_TIMESTAMP(6)")


class Base(DeclarativeBase):
    pass


def _created() -> Mapped[datetime]:
    return mapped_column(DT, server_default=NOW)


def _updated() -> Mapped[datetime]:
    return mapped_column(DT, server_default=NOW, server_onupdate=FetchedValue())


def _version() -> Mapped[int]:
    return mapped_column(Integer, default=1)


def _fk(target: str, **kw: Any) -> Any:
    return ForeignKey(target, **kw)


# --------------------------------------------------------------------------- catalog


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    username: Mapped[str] = mapped_column(String(64))
    display_name: Mapped[str] = mapped_column(String(128))
    role: Mapped[str] = mapped_column(String(16), default="PLANNER")
    api_token_hash: Mapped[str] = mapped_column(String(64))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _updated()


class LocationRow(Base):
    __tablename__ = "locations"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    code: Mapped[str] = mapped_column(String(32))
    name: Mapped[str] = mapped_column(String(128))
    timezone: Mapped[str | None] = mapped_column(String(64))
    handling_days: Mapped[int] = mapped_column(SmallInteger, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    version: Mapped[int] = _version()
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _updated()


class Customer(Base):
    __tablename__ = "customers"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    name: Mapped[str] = mapped_column(String(255))
    preferred_location_id: Mapped[int | None] = mapped_column(BigInteger, _fk("locations.id"))
    version: Mapped[int] = _version()
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _updated()


class Sku(Base):
    __tablename__ = "skus"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    sku_code: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(255))
    uom: Mapped[str | None] = mapped_column(String(16))
    lead_time_days: Mapped[int | None] = mapped_column(SmallInteger)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    plan_version: Mapped[int] = mapped_column(BigInteger, default=0)
    planned_at: Mapped[datetime | None] = mapped_column(DT)
    version: Mapped[int] = _version()
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _updated()


# --------------------------------------------------------------------------- supply


class InventoryBalance(Base):
    __tablename__ = "inventory_balances"
    sku_id: Mapped[int] = mapped_column(BigInteger, _fk("skus.id"), primary_key=True)
    location_id: Mapped[int] = mapped_column(BigInteger, _fk("locations.id"), primary_key=True)
    on_hand: Mapped[int] = mapped_column(Integer, default=0)
    hard_reserved: Mapped[int] = mapped_column(Integer, default=0)
    free_on_hand: Mapped[int] = mapped_column(Integer, Computed("on_hand - hard_reserved", persisted=False))
    version: Mapped[int] = _version()
    updated_at: Mapped[datetime] = _updated()


class InventoryLedger(Base):
    __tablename__ = "inventory_ledger"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    sku_id: Mapped[int] = mapped_column(BigInteger, _fk("skus.id"))
    location_id: Mapped[int] = mapped_column(BigInteger, _fk("locations.id"))
    delta: Mapped[int] = mapped_column(Integer)
    on_hand_after: Mapped[int] = mapped_column(Integer)
    source_type: Mapped[str] = mapped_column(String(16))
    source_id: Mapped[int | None] = mapped_column(BigInteger)
    reason: Mapped[str | None] = mapped_column(String(500))
    actor_id: Mapped[int | None] = mapped_column(BigInteger, _fk("users.id"))
    request_id: Mapped[str | None] = mapped_column(String(36))
    created_at: Mapped[datetime] = _created()


class Receipt(Base):
    __tablename__ = "receipts"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    receipt_number: Mapped[str] = mapped_column(String(64))
    sku_id: Mapped[int] = mapped_column(BigInteger, _fk("skus.id"))
    location_id: Mapped[int] = mapped_column(BigInteger, _fk("locations.id"))
    quantity: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16), default="PLANNED")
    expected_arrival_time: Mapped[datetime] = mapped_column(DT)
    original_expected_arrival: Mapped[datetime] = mapped_column(DT)
    received_qty: Mapped[int | None] = mapped_column(Integer)
    received_at: Mapped[datetime | None] = mapped_column(DT)
    canceled_at: Mapped[datetime | None] = mapped_column(DT)
    cancel_reason: Mapped[str | None] = mapped_column(String(500))
    source_updated_at: Mapped[datetime | None] = mapped_column(DT)
    version: Mapped[int] = _version()
    created_by: Mapped[int | None] = mapped_column(BigInteger, _fk("users.id"))
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _updated()


class ReceiptHistory(Base):
    __tablename__ = "receipt_history"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    receipt_id: Mapped[int] = mapped_column(BigInteger, _fk("receipts.id"))
    change_type: Mapped[str] = mapped_column(String(16))
    old_expected_arrival: Mapped[datetime | None] = mapped_column(DT)
    new_expected_arrival: Mapped[datetime | None] = mapped_column(DT)
    old_quantity: Mapped[int | None] = mapped_column(Integer)
    new_quantity: Mapped[int | None] = mapped_column(Integer)
    old_status: Mapped[str | None] = mapped_column(String(16))
    new_status: Mapped[str | None] = mapped_column(String(16))
    reason: Mapped[str | None] = mapped_column(String(500))
    actor_id: Mapped[int | None] = mapped_column(BigInteger, _fk("users.id"))
    source_updated_at: Mapped[datetime | None] = mapped_column(DT)
    created_at: Mapped[datetime] = _created()


# --------------------------------------------------------------------------- demand & plan


class Order(Base):
    __tablename__ = "orders"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    order_number: Mapped[str] = mapped_column(String(64))
    customer_id: Mapped[int | None] = mapped_column(BigInteger, _fk("customers.id"))
    customer_name: Mapped[str] = mapped_column(String(255))
    priority: Mapped[str] = mapped_column(String(8), default="MED")
    status: Mapped[str] = mapped_column(String(16), default="DRAFT")
    requested_ship_date: Mapped[date | None] = mapped_column(Date)
    preferred_location_id: Mapped[int | None] = mapped_column(BigInteger, _fk("locations.id"))
    confirmed_at: Mapped[datetime | None] = mapped_column(DT)
    closed_at: Mapped[datetime | None] = mapped_column(DT)
    cancel_reason: Mapped[str | None] = mapped_column(String(500))
    promised_date: Mapped[date | None] = mapped_column(Date)
    risk_score: Mapped[int] = mapped_column(Integer, default=0)
    open_exception_count: Mapped[int] = mapped_column(Integer, default=0)
    version: Mapped[int] = _version()
    created_by: Mapped[int | None] = mapped_column(BigInteger, _fk("users.id"))
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _updated()


class OrderLine(Base):
    __tablename__ = "order_lines"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    order_id: Mapped[int] = mapped_column(BigInteger, _fk("orders.id", ondelete="CASCADE"))
    line_no: Mapped[int] = mapped_column(SmallInteger)
    sku_id: Mapped[int] = mapped_column(BigInteger, _fk("skus.id"))
    qty: Mapped[int] = mapped_column(Integer)
    preferred_location_id: Mapped[int | None] = mapped_column(BigInteger, _fk("locations.id"))
    released_qty: Mapped[int] = mapped_column(Integer, default=0)
    shipped_qty: Mapped[int] = mapped_column(Integer, default=0)
    canceled_qty: Mapped[int] = mapped_column(Integer, default=0)
    open_qty: Mapped[int] = mapped_column(
        Integer, Computed("qty - released_qty - shipped_qty - canceled_qty", persisted=True)
    )
    planned_location_id: Mapped[int | None] = mapped_column(BigInteger, _fk("locations.id"))
    allocated_qty: Mapped[int] = mapped_column(Integer, default=0)
    pegged_qty: Mapped[int] = mapped_column(Integer, default=0)
    short_qty: Mapped[int] = mapped_column(Integer, default=0)
    backordered_qty: Mapped[int] = mapped_column(Integer, Computed("pegged_qty + short_qty", persisted=True))
    promised_date: Mapped[date | None] = mapped_column(Date)
    promise_basis: Mapped[str | None] = mapped_column(String(24))
    promise_reason: Mapped[str | None] = mapped_column(String(500))
    plan_version: Mapped[int | None] = mapped_column(BigInteger)
    planned_at: Mapped[datetime | None] = mapped_column(DT)
    override_date: Mapped[date | None] = mapped_column(Date)
    override_reason: Mapped[str | None] = mapped_column(String(500))
    override_by: Mapped[int | None] = mapped_column(BigInteger, _fk("users.id"))
    override_at: Mapped[datetime | None] = mapped_column(DT)
    effective_promised_date: Mapped[date | None] = mapped_column(
        Date, Computed("COALESCE(override_date, promised_date)", persisted=True)
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DT)
    active_sku_id: Mapped[int | None] = mapped_column(
        BigInteger, Computed("IF(deleted_at IS NULL, sku_id, NULL)", persisted=True)
    )
    version: Mapped[int] = _version()
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _updated()

    @property
    def is_closed(self) -> bool:
        return self.shipped_qty + self.canceled_qty >= self.qty


class Shipment(Base):
    __tablename__ = "shipments"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    order_id: Mapped[int] = mapped_column(BigInteger, _fk("orders.id"))
    order_line_id: Mapped[int] = mapped_column(BigInteger, _fk("order_lines.id"))
    sku_id: Mapped[int] = mapped_column(BigInteger, _fk("skus.id"))
    location_id: Mapped[int] = mapped_column(BigInteger, _fk("locations.id"))
    qty: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16), default="RELEASED")
    released_at: Mapped[datetime] = mapped_column(DT, server_default=NOW)
    shipped_at: Mapped[datetime | None] = mapped_column(DT)
    canceled_at: Mapped[datetime | None] = mapped_column(DT)
    reason: Mapped[str | None] = mapped_column(String(500))
    version: Mapped[int] = _version()
    created_by: Mapped[int | None] = mapped_column(BigInteger, _fk("users.id"))
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _updated()


class Allocation(Base):
    __tablename__ = "allocations"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    order_line_id: Mapped[int] = mapped_column(BigInteger, _fk("order_lines.id", ondelete="CASCADE"))
    order_id: Mapped[int] = mapped_column(BigInteger, _fk("orders.id", ondelete="CASCADE"))
    sku_id: Mapped[int] = mapped_column(BigInteger, _fk("skus.id"))
    location_id: Mapped[int] = mapped_column(BigInteger, _fk("locations.id"))
    source_type: Mapped[str] = mapped_column(String(16))
    receipt_id: Mapped[int | None] = mapped_column(BigInteger, _fk("receipts.id"))
    source_key: Mapped[int] = mapped_column(BigInteger, Computed("IFNULL(receipt_id, 0)", persisted=True))
    qty: Mapped[int] = mapped_column(Integer)
    available_date: Mapped[date] = mapped_column(Date)
    plan_version: Mapped[int] = mapped_column(BigInteger)
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _updated()


# --------------------------------------------------------------------------- operations


class ExceptionRow(Base):
    __tablename__ = "exceptions"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    order_id: Mapped[int] = mapped_column(BigInteger, _fk("orders.id"))
    order_line_id: Mapped[int] = mapped_column(BigInteger, _fk("order_lines.id"))
    sku_id: Mapped[int] = mapped_column(BigInteger, _fk("skus.id"))
    type: Mapped[str] = mapped_column(String(32))
    severity: Mapped[int] = mapped_column(SmallInteger)
    status: Mapped[str] = mapped_column(String(16), default="OPEN")
    receipt_id: Mapped[int | None] = mapped_column(BigInteger, _fk("receipts.id"))
    details: Mapped[dict | None] = mapped_column(JSON)
    first_detected_at: Mapped[datetime] = mapped_column(DT, server_default=NOW)
    last_evaluated_at: Mapped[datetime] = mapped_column(DT, server_default=NOW)
    acknowledged_by: Mapped[int | None] = mapped_column(BigInteger, _fk("users.id"))
    acknowledged_at: Mapped[datetime | None] = mapped_column(DT)
    ack_note: Mapped[str | None] = mapped_column(String(500))
    resolved_at: Mapped[datetime | None] = mapped_column(DT)
    resolved_by: Mapped[str | None] = mapped_column(String(8))
    resolution: Mapped[str | None] = mapped_column(String(24))
    open_key: Mapped[str | None] = mapped_column(
        String(64),
        Computed("IF(status <> 'RESOLVED', CONCAT(order_line_id, ':', type), NULL)", persisted=True),
    )


class AuditLog(Base):
    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    occurred_at: Mapped[datetime] = mapped_column(DT, server_default=NOW)
    actor_type: Mapped[str] = mapped_column(String(8))
    actor_id: Mapped[int | None] = mapped_column(BigInteger)
    action: Mapped[str] = mapped_column(String(64))
    entity_type: Mapped[str] = mapped_column(String(32))
    entity_id: Mapped[int] = mapped_column(BigInteger)
    order_id: Mapped[int | None] = mapped_column(BigInteger)
    sku_id: Mapped[int | None] = mapped_column(BigInteger)
    location_id: Mapped[int | None] = mapped_column(BigInteger)
    reason: Mapped[str | None] = mapped_column(Text)
    before_json: Mapped[dict | None] = mapped_column(JSON)
    after_json: Mapped[dict | None] = mapped_column(JSON)
    request_id: Mapped[str | None] = mapped_column(String(36))
    ai_interaction_id: Mapped[int | None] = mapped_column(BigInteger)


class IdempotencyKey(Base):
    __tablename__ = "idempotency_keys"
    user_id: Mapped[int] = mapped_column(BigInteger, _fk("users.id"), primary_key=True)
    idem_key: Mapped[str] = mapped_column(String(128), primary_key=True)
    method: Mapped[str] = mapped_column(String(8))
    path: Mapped[str] = mapped_column(String(255))
    request_hash: Mapped[str] = mapped_column(String(64))
    state: Mapped[str] = mapped_column(String(16), default="IN_PROGRESS")
    response_status: Mapped[int | None] = mapped_column(SmallInteger)
    response_body: Mapped[Any | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = _created()
    expires_at: Mapped[datetime] = mapped_column(DT)


class AiInteraction(Base):
    __tablename__ = "ai_interactions"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    feature: Mapped[str] = mapped_column(String(32))
    user_id: Mapped[int] = mapped_column(BigInteger, _fk("users.id"))
    order_id: Mapped[int | None] = mapped_column(BigInteger)
    input_text: Mapped[str | None] = mapped_column(MEDIUMTEXT)
    context_json: Mapped[Any | None] = mapped_column(JSON)
    prompt_version: Mapped[str] = mapped_column(String(32))
    model: Mapped[str] = mapped_column(String(64))
    prompt_text: Mapped[str] = mapped_column(MEDIUMTEXT)
    response_text: Mapped[str | None] = mapped_column(MEDIUMTEXT)
    proposal_json: Mapped[Any | None] = mapped_column(JSON)
    entity_versions: Mapped[Any | None] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(16))
    error_message: Mapped[str | None] = mapped_column(Text)
    input_tokens: Mapped[int | None] = mapped_column(Integer)
    output_tokens: Mapped[int | None] = mapped_column(Integer)
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    decided_by: Mapped[int | None] = mapped_column(BigInteger, _fk("users.id"))
    decided_at: Mapped[datetime | None] = mapped_column(DT)
    apply_result: Mapped[Any | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _updated()

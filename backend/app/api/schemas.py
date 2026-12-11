"""Request and response models for /api/v1.

Inputs use strict types: datetimes must carry a timezone (AwareDatetime), and
quantities are integers. PATCH bodies tell "field absent" apart from "set to
null" with model_fields_set.
"""
from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Annotated, Any, Generic, Literal, TypeVar

from pydantic import AfterValidator, AwareDatetime, BaseModel, ConfigDict, Field

# MySQL hands back naive UTC; responses always carry an explicit offset.
UtcDatetime = Annotated[datetime, AfterValidator(lambda v: v if v.tzinfo else v.replace(tzinfo=UTC))]

Priority = Literal["LOW", "MED", "HIGH"]
OrderStatus = Literal["DRAFT", "CONFIRMED", "FULFILLING", "SHIPPED", "CANCELED"]
ReceiptStatus = Literal["PLANNED", "IN_TRANSIT", "RECEIVED", "CANCELED"]
ExceptionType = Literal[
    "UNPROMISABLE", "INBOUND_CANCELED", "HIGH_PRI_NOT_ON_HAND", "LATE_VS_REQUESTED", "INBOUND_DELAYED",
    "RECEIPT_OVERDUE", "PROMISE_SLIPPED", "BACKORDERED", "OVERRIDE_UNSUPPORTED",
]

T = TypeVar("T")


class In(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Out(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class Page(Out, Generic[T]):
    items: list[T]
    total: int
    limit: int
    offset: int


class ErrorBody(BaseModel):
    code: str
    message: str
    details: Any = None


class ErrorEnvelope(BaseModel):
    error: ErrorBody


# --------------------------------------------------------------------------- catalog


class LocationIn(In):
    code: str = Field(min_length=1, max_length=32)
    name: str = Field(min_length=1, max_length=128)
    timezone: str | None = None
    handling_days: int = Field(0, ge=0)
    is_active: bool = True


class LocationPatch(In):
    expected_version: int
    name: str | None = None
    timezone: str | None = None
    handling_days: int | None = Field(None, ge=0)
    is_active: bool | None = None


class LocationOut(Out):
    id: int
    code: str
    name: str
    timezone: str | None
    handling_days: int
    is_active: bool
    version: int


class SkuIn(In):
    sku_code: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=255)
    uom: str | None = Field(None, max_length=16)
    lead_time_days: int | None = Field(None, ge=0)


class SkuPatch(In):
    expected_version: int
    name: str | None = None
    uom: str | None = None
    lead_time_days: int | None = Field(None, ge=0)
    is_active: bool | None = None


class SkuOut(Out):
    id: int
    sku_code: str
    name: str
    uom: str | None
    lead_time_days: int | None
    is_active: bool
    plan_version: int
    version: int


class CustomerIn(In):
    name: str = Field(min_length=1, max_length=255)
    preferred_location_id: int | None = None


class CustomerOut(Out):
    id: int
    name: str
    preferred_location_id: int | None
    version: int


# --------------------------------------------------------------------------- inventory


class AdjustmentIn(In):
    sku_id: int
    location_id: int
    delta: int
    reason: str = Field(min_length=1, max_length=500)
    expected_version: int | None = None


class BalanceOut(Out):
    sku_id: int
    location_id: int
    on_hand: int
    hard_reserved: int
    free_on_hand: int
    version: int


class AtpPointOut(BaseModel):
    date: date
    cumulative_supply: int
    cumulative_allocated: int
    atp: int


class AtpOut(BaseModel):
    sku_id: int
    as_of: UtcDatetime
    locations: dict[int, list[AtpPointOut]]


# --------------------------------------------------------------------------- receipts


class ReceiptIn(In):
    receipt_number: str = Field(min_length=1, max_length=64)
    sku_id: int
    location_id: int
    quantity: int = Field(gt=0)
    expected_arrival_time: AwareDatetime
    status: Literal["PLANNED", "IN_TRANSIT"] = "PLANNED"


class ReceiptBulkIn(In):
    receipts: list[ReceiptIn] = Field(min_length=1, max_length=500)


class ReceiptPatch(In):
    expected_version: int
    expected_arrival_time: AwareDatetime | None = None
    quantity: int | None = Field(None, gt=0)
    status: Literal["PLANNED", "IN_TRANSIT"] | None = None
    reason: str | None = Field(None, max_length=500)


class ReceiveIn(In):
    received_qty: int | None = Field(None, gt=0)


class ReasonIn(In):
    reason: str = Field(min_length=1, max_length=500)
    expected_version: int | None = None


class ExpediteIn(In):
    new_arrival_time: AwareDatetime
    reason: str = Field(min_length=1, max_length=500)
    expected_version: int


class EtaFeedIn(In):
    expected_arrival_time: AwareDatetime
    source_updated_at: AwareDatetime


class ReceiptHistoryOut(Out):
    change_type: str
    old_expected_arrival: UtcDatetime | None
    new_expected_arrival: UtcDatetime | None
    old_quantity: int | None
    new_quantity: int | None
    old_status: str | None
    new_status: str | None
    reason: str | None
    actor_id: int | None
    created_at: UtcDatetime


class ReceiptOut(Out):
    id: int
    receipt_number: str
    sku_id: int
    location_id: int
    quantity: int
    status: ReceiptStatus
    expected_arrival_time: UtcDatetime
    original_expected_arrival: UtcDatetime
    is_delayed: bool
    received_qty: int | None
    received_at: UtcDatetime | None
    canceled_at: UtcDatetime | None
    cancel_reason: str | None
    version: int
    dependent_lines: int = 0
    history: list[ReceiptHistoryOut] | None = None
    already_received: bool | None = None
    already_canceled: bool | None = None
    ignored_stale: bool | None = None


# --------------------------------------------------------------------------- orders


class OrderLineIn(In):
    sku_id: int
    qty: int = Field(gt=0)
    preferred_location_id: int | None = None


class OrderIn(In):
    order_number: str = Field(min_length=1, max_length=64)
    customer_name: str = Field(min_length=1, max_length=255)
    customer_id: int | None = None
    priority: Priority = "MED"
    requested_ship_date: date | None = None
    preferred_location_id: int | None = None
    lines: list[OrderLineIn] = Field(default_factory=list, max_length=200)
    confirm: bool = False


class OrderBulkIn(In):
    orders: list[OrderIn] = Field(min_length=1, max_length=500)


class OrderPatch(In):
    expected_version: int
    customer_name: str | None = None
    priority: Priority | None = None
    requested_ship_date: date | None = None
    preferred_location_id: int | None = None


class VersionIn(In):
    expected_version: int | None = None


class AddLineIn(OrderLineIn):
    expected_version: int


class LinePatch(In):
    expected_version: int
    qty: int | None = Field(None, gt=0)
    preferred_location_id: int | None = None


class ReleaseIn(In):
    qty: int = Field(gt=0)
    reason: str | None = Field(None, max_length=500)
    expected_version: int | None = None


class OverrideIn(In):
    override_date: date
    reason: str = Field(min_length=1, max_length=500)
    expected_version: int


class ReassignIn(In):
    location_id: int
    reason: str = Field(min_length=1, max_length=500)
    expected_version: int
    force: bool = False


class NoteIn(In):
    note: str | None = Field(None, max_length=500)


class PegOut(Out):
    location_id: int
    source_type: Literal["ON_HAND", "RECEIPT"]
    receipt_id: int | None
    receipt_number: str | None = None
    qty: int
    available_date: date


class ShipmentOut(Out):
    id: int
    order_id: int
    order_line_id: int
    sku_id: int
    location_id: int
    qty: int
    status: Literal["RELEASED", "SHIPPED", "CANCELED"]
    released_at: UtcDatetime
    shipped_at: UtcDatetime | None
    canceled_at: UtcDatetime | None
    reason: str | None
    already_shipped: bool | None = None


class OrderLineOut(Out):
    id: int
    line_no: int
    sku_id: int
    sku_code: str | None = None
    qty: int
    preferred_location_id: int | None
    released_qty: int
    shipped_qty: int
    canceled_qty: int
    open_qty: int
    planned_location_id: int | None
    allocated_qty: int
    pegged_qty: int
    short_qty: int
    backordered_qty: int
    promised_date: date | None
    promise_basis: str | None
    promise_reason: str | None
    override_date: date | None
    override_reason: str | None
    effective_promised_date: date | None
    deleted: bool
    pegs: list[PegOut] = []


class ExceptionOut(Out):
    id: int
    order_id: int
    order_number: str | None = None
    customer_name: str | None = None
    priority: Priority | None = None
    order_line_id: int
    sku_id: int
    type: ExceptionType
    severity: int
    status: Literal["OPEN", "ACKNOWLEDGED", "RESOLVED"]
    receipt_id: int | None
    details: dict | None
    first_detected_at: UtcDatetime
    last_evaluated_at: UtcDatetime
    acknowledged_by: int | None
    acknowledged_at: UtcDatetime | None
    ack_note: str | None
    resolved_at: UtcDatetime | None
    resolved_by: str | None
    resolution: str | None
    order_risk_score: int | None = None


class OrderSummaryOut(Out):
    id: int
    order_number: str
    customer_name: str
    customer_id: int | None
    priority: Priority
    status: OrderStatus
    requested_ship_date: date | None
    preferred_location_id: int | None
    confirmed_at: UtcDatetime | None
    closed_at: UtcDatetime | None
    promised_date: date | None
    risk_score: int
    open_exception_count: int
    exception_types: list[str] = []
    version: int
    created_at: UtcDatetime


class OrderDetailOut(OrderSummaryOut):
    cancel_reason: str | None
    lines: list[OrderLineOut]
    shipments: list[ShipmentOut]
    exceptions: list[ExceptionOut]


class ReassignOut(BaseModel):
    line: OrderLineOut
    previous_location_id: int | None
    previous_promised_date: date | None
    new_promised_date: date | None


# --------------------------------------------------------------------------- timeline, audit, dry-run


class TimelineEventOut(BaseModel):
    date: date | None
    at: UtcDatetime | None = None
    kind: str
    qty: int | None = None
    ref: str | None = None
    detail: str
    this_order: bool = False


class TimelineSectionOut(BaseModel):
    line_id: int
    sku_id: int
    sku_code: str
    location_id: int | None
    location_code: str | None
    atp: list[AtpPointOut]
    events: list[TimelineEventOut]


class AuditOut(Out):
    id: int
    occurred_at: UtcDatetime
    actor_type: str
    actor_id: int | None
    action: str
    entity_type: str
    entity_id: int
    order_id: int | None
    sku_id: int | None
    location_id: int | None
    reason: str | None
    before_json: Any
    after_json: Any
    request_id: str | None
    ai_interaction_id: int | None


class PlanChangeOut(BaseModel):
    line_id: int
    order_id: int
    order_number: str
    sku_id: int
    before: dict | None
    after: dict | None


class DryRunOut(BaseModel):
    dry_run: Literal[True] = True
    result: Any
    plan_changes: list[PlanChangeOut]

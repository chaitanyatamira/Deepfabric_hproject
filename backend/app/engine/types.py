"""Engine input and output types.

Everything here is immutable. The engine is a pure function of these values:
it does no I/O and never reads the clock. Callers build a SkuSnapshot from the
database (under the SKU row lock) and persist the resulting SkuPlan via diff.py.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from enum import Enum, IntEnum


class Priority(IntEnum):
    """Higher value ranks first (RULES 4.3)."""

    LOW = 1
    MED = 2
    HIGH = 3


class SourceType(str, Enum):
    ON_HAND = "ON_HAND"
    RECEIPT = "RECEIPT"


class PromiseBasis(str, Enum):
    ON_HAND = "ON_HAND"
    INBOUND = "INBOUND"
    ESTIMATED_LEAD_TIME = "ESTIMATED_LEAD_TIME"
    UNPROMISABLE = "UNPROMISABLE"


OPEN_RECEIPT_STATUSES = frozenset({"PLANNED", "IN_TRANSIT"})


# --------------------------------------------------------------------------- inputs


@dataclass(frozen=True)
class Location:
    id: int
    code: str
    timezone: str | None = None  # IANA name; None means EngineConfig.default_tz
    handling_days: int = 0
    is_active: bool = True


@dataclass(frozen=True)
class OnHandSupply:
    location_id: int
    free_qty: int  # on_hand - hard_reserved: units the engine may allocate


@dataclass(frozen=True)
class ReceiptSupply:
    id: int
    receipt_number: str
    location_id: int
    qty: int
    expected_arrival: datetime  # timezone-aware, UTC
    status: str  # PLANNED | IN_TRANSIT; other statuses are not supply


@dataclass(frozen=True)
class DemandLine:
    line_id: int
    order_id: int
    order_number: str
    line_no: int
    priority: Priority
    confirmed_at: datetime
    open_qty: int  # qty - released - shipped - canceled
    line_preferred_location_id: int | None = None
    order_preferred_location_id: int | None = None
    customer_preferred_location_id: int | None = None

    @property
    def preferred_location_id(self) -> int | None:
        """Line > order > customer (RULES 4.5)."""
        for loc in (
            self.line_preferred_location_id,
            self.order_preferred_location_id,
            self.customer_preferred_location_id,
        ):
            if loc is not None:
                return loc
        return None

    @property
    def rank_key(self) -> tuple:
        """Total order over demand (RULES 4.3). line_id makes it total even for bad data."""
        return (-int(self.priority), self.confirmed_at, self.order_number, self.line_no, self.line_id)


@dataclass(frozen=True)
class SkuSnapshot:
    sku_id: int
    sku_code: str
    lead_time_days: int | None
    on_hand: tuple[OnHandSupply, ...] = ()
    receipts: tuple[ReceiptSupply, ...] = ()
    demand: tuple[DemandLine, ...] = ()


@dataclass(frozen=True)
class EngineConfig:
    horizon_days: int = 90
    default_tz: str = "UTC"


# --------------------------------------------------------------------------- outputs


@dataclass(frozen=True)
class Peg:
    line_id: int
    location_id: int
    source_type: SourceType
    receipt_id: int | None
    qty: int
    available_date: date  # local date at location_id

    @property
    def source_key(self) -> int:
        """Matches the allocations.source_key generated column: 0 means on-hand."""
        return self.receipt_id or 0


@dataclass(frozen=True)
class LinePlan:
    line_id: int
    order_id: int
    open_qty: int
    planned_location_id: int | None
    allocated_qty: int  # covered by on-hand
    pegged_qty: int  # covered by inbound receipts
    short_qty: int  # no supply within horizon
    promised_date: date | None
    promise_basis: PromiseBasis
    promise_reason: str
    pegs: tuple[Peg, ...] = field(default=())

    @property
    def backordered_qty(self) -> int:
        return self.pegged_qty + self.short_qty


@dataclass(frozen=True)
class SkuPlan:
    sku_id: int
    lines: tuple[LinePlan, ...]  # in rank order

    def line(self, line_id: int) -> LinePlan:
        for lp in self.lines:
            if lp.line_id == line_id:
                return lp
        raise KeyError(line_id)

    @property
    def pegs(self) -> tuple[Peg, ...]:
        return tuple(p for lp in self.lines for p in lp.pegs)

"""Allocation / ATP / promise engine. Pure functions only; see RULES.md section 4."""
from .allocate import allocate, build_supply_buckets
from .atp import AtpPoint, atp_on, compute_atp
from .diff import PlanDiff, PromiseChange, StoredLinePlan, StoredPeg, diff_plan
from .types import (
    DemandLine,
    EngineConfig,
    LinePlan,
    Location,
    OnHandSupply,
    Peg,
    Priority,
    PromiseBasis,
    ReceiptSupply,
    SkuPlan,
    SkuSnapshot,
    SourceType,
)

__all__ = [
    "AtpPoint",
    "DemandLine",
    "EngineConfig",
    "LinePlan",
    "Location",
    "OnHandSupply",
    "Peg",
    "PlanDiff",
    "Priority",
    "PromiseBasis",
    "PromiseChange",
    "ReceiptSupply",
    "SkuPlan",
    "SkuSnapshot",
    "SourceType",
    "StoredLinePlan",
    "StoredPeg",
    "allocate",
    "atp_on",
    "build_supply_buckets",
    "compute_atp",
    "diff_plan",
]

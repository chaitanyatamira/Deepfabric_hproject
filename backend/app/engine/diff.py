"""Diff a freshly computed plan against what is stored (RULES 4.8).

The persistence layer writes only what this returns. If the plan has not
changed, the diff is empty and nothing is written. That is how rerunning the
engine stays idempotent: plan_version, audit rows and exceptions are left alone.

Pure: the caller loads the stored state and applies the result.
"""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date

from .types import LinePlan, Peg, PromiseBasis, SkuPlan, SourceType


@dataclass(frozen=True)
class StoredPeg:
    id: int
    line_id: int
    location_id: int
    source_type: SourceType
    receipt_id: int | None
    qty: int
    available_date: date

    @property
    def key(self) -> tuple[int, int]:
        return (self.line_id, self.receipt_id or 0)


@dataclass(frozen=True)
class StoredLinePlan:
    """The engine-owned columns of an order_lines row."""

    line_id: int
    planned_location_id: int | None = None
    allocated_qty: int = 0
    pegged_qty: int = 0
    short_qty: int = 0
    promised_date: date | None = None
    promise_basis: PromiseBasis | None = None
    promise_reason: str | None = None

    @property
    def is_blank(self) -> bool:
        return self == StoredLinePlan(line_id=self.line_id)


@dataclass(frozen=True)
class PromiseChange:
    line_id: int
    old: date | None
    new: date | None
    old_basis: PromiseBasis | None = None
    old_location_id: int | None = None

    @property
    def slipped(self) -> bool:
        """Later by at least a day, or lost entirely (RULES 9 PROMISE_SLIPPED)."""
        if self.old is None:
            return False
        return self.new is None or self.new > self.old


@dataclass(frozen=True)
class PlanDiff:
    line_updates: tuple[LinePlan, ...] = ()
    lines_cleared: tuple[int, ...] = ()
    pegs_to_insert: tuple[Peg, ...] = ()
    pegs_to_update: tuple[tuple[int, Peg], ...] = ()  # (stored peg id, new values)
    pegs_to_delete: tuple[int, ...] = ()  # stored peg ids
    promise_changes: tuple[PromiseChange, ...] = ()
    dropped_receipt_pegs: tuple[tuple[int, int], ...] = ()  # (line_id, receipt_id)

    @property
    def is_empty(self) -> bool:
        return not (
            self.line_updates
            or self.lines_cleared
            or self.pegs_to_insert
            or self.pegs_to_update
            or self.pegs_to_delete
        )


def _as_stored(lp: LinePlan) -> StoredLinePlan:
    return StoredLinePlan(
        line_id=lp.line_id,
        planned_location_id=lp.planned_location_id,
        allocated_qty=lp.allocated_qty,
        pegged_qty=lp.pegged_qty,
        short_qty=lp.short_qty,
        promised_date=lp.promised_date,
        promise_basis=lp.promise_basis,
        promise_reason=lp.promise_reason,
    )


def diff_plan(
    stored_lines: Iterable[StoredLinePlan],
    stored_pegs: Iterable[StoredPeg],
    new: SkuPlan,
) -> PlanDiff:
    """stored_lines must cover every line of the SKU that currently holds plan data."""
    old_lines = {s.line_id: s for s in stored_lines}
    new_lines = {lp.line_id: lp for lp in new.lines}

    line_updates: list[LinePlan] = []
    promise_changes: list[PromiseChange] = []
    for lp in new.lines:
        old = old_lines.get(lp.line_id)
        if old is None or old != _as_stored(lp):
            line_updates.append(lp)
        if old is not None and old.promised_date != lp.promised_date:
            promise_changes.append(PromiseChange(lp.line_id, old.promised_date, lp.promised_date,
                                                  old.promise_basis, old.planned_location_id))

    lines_cleared = tuple(
        sorted(lid for lid, s in old_lines.items() if lid not in new_lines and not s.is_blank)
    )

    old_pegs = {p.key: p for p in stored_pegs}
    new_pegs = {(p.line_id, p.source_key): p for p in new.pegs}

    to_insert = [p for k, p in new_pegs.items() if k not in old_pegs]
    to_update: list[tuple[int, Peg]] = []
    for k, p in new_pegs.items():
        o = old_pegs.get(k)
        if o is not None and (o.qty, o.available_date, o.location_id) != (p.qty, p.available_date, p.location_id):
            to_update.append((o.id, p))
    removed = [o for k, o in old_pegs.items() if k not in new_pegs]

    return PlanDiff(
        line_updates=tuple(line_updates),
        lines_cleared=lines_cleared,
        pegs_to_insert=tuple(to_insert),
        pegs_to_update=tuple(to_update),
        pegs_to_delete=tuple(sorted(o.id for o in removed)),
        promise_changes=tuple(promise_changes),
        dropped_receipt_pegs=tuple(
            sorted((o.line_id, o.receipt_id) for o in removed if o.receipt_id is not None)
        ),
    )

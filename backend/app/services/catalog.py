"""SKUs, locations, customers.

Changes that affect plans (a location's timezone, handling days or active
flag; a SKU's lead time) replan the affected SKUs in the same transaction. A
location change touches every SKU, so it locks them all, ascending, before
anything else.
"""
from __future__ import annotations

from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import Customer, LocationRow, Sku

from . import audit, planning
from .context import RequestContext
from .errors import Conflict, NotFound, ValidationFailed, check_version
from .locking import lock_skus

UNSET: Any = object()


def _all_sku_ids(session: Session) -> list[int]:
    return list(session.scalars(select(Sku.id).order_by(Sku.id)))


def _check_tz(tz: str | None) -> None:
    if tz is None:
        return
    try:
        ZoneInfo(tz)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValidationFailed(f"unknown timezone {tz!r}; use an IANA name like America/New_York") from exc


def _flush_unique(session: Session, what: str) -> None:
    try:
        session.flush()
    except IntegrityError as exc:
        raise Conflict(f"{what} already exists", code="duplicate") from exc


def location_dict(r: LocationRow) -> dict:
    return {"code": r.code, "name": r.name, "timezone": r.timezone, "handling_days": r.handling_days,
            "is_active": r.is_active, "version": r.version}


def sku_dict(r: Sku) -> dict:
    return {"sku_code": r.sku_code, "name": r.name, "uom": r.uom, "lead_time_days": r.lead_time_days,
            "is_active": r.is_active, "version": r.version}


# --------------------------------------------------------------------------- locations


def create_location(session: Session, ctx: RequestContext, *, code: str, name: str, timezone: str | None = None,
                    handling_days: int = 0, is_active: bool = True) -> LocationRow:
    if not code.strip() or not name.strip():
        raise ValidationFailed("code and name are required")
    if handling_days < 0:
        raise ValidationFailed("handling_days must be >= 0")
    _check_tz(timezone)
    # An active location with no stock can still become a line's planned location (lowest code
    # when nothing covers it), so every SKU is replanned.
    sku_ids = _all_sku_ids(session)
    lock_skus(session, sku_ids)
    row = LocationRow(code=code.strip(), name=name.strip(), timezone=timezone, handling_days=handling_days,
                      is_active=is_active, version=1)
    session.add(row)
    _flush_unique(session, f"location {code}")
    audit.record(session, ctx, action="LOCATION_CREATED", entity_type="location", entity_id=row.id,
                 location_id=row.id, after=location_dict(row))
    planning.recompute_skus(session, ctx, sku_ids)
    return row


def update_location(session: Session, ctx: RequestContext, location_id: int, *, expected_version: int,
                    name: str = UNSET, timezone: str | None = UNSET, handling_days: int = UNSET,
                    is_active: bool = UNSET) -> LocationRow:
    sku_ids = _all_sku_ids(session)
    lock_skus(session, sku_ids)
    row = session.execute(select(LocationRow).where(LocationRow.id == location_id).with_for_update()).scalar_one_or_none()
    if row is None:
        raise NotFound(f"location {location_id} not found")
    check_version("location", row.id, expected_version, row.version)
    before = location_dict(row)
    if name is not UNSET:
        if not name or not name.strip():
            raise ValidationFailed("name is required")
        row.name = name.strip()
    if timezone is not UNSET:
        _check_tz(timezone)
        row.timezone = timezone
    if handling_days is not UNSET:
        if handling_days < 0:
            raise ValidationFailed("handling_days must be >= 0")
        row.handling_days = handling_days
    if is_active is not UNSET:
        row.is_active = is_active
    row.version += 1
    audit.record(session, ctx, action="LOCATION_UPDATED", entity_type="location", entity_id=row.id,
                 location_id=row.id, before=before, after=location_dict(row))
    planning.recompute_skus(session, ctx, sku_ids)
    return row


# --------------------------------------------------------------------------- skus


def create_sku(session: Session, ctx: RequestContext, *, sku_code: str, name: str, uom: str | None = None,
               lead_time_days: int | None = None) -> Sku:
    if not sku_code.strip() or not name.strip():
        raise ValidationFailed("sku_code and name are required")
    if lead_time_days is not None and lead_time_days < 0:
        raise ValidationFailed("lead_time_days must be >= 0")
    row = Sku(sku_code=sku_code.strip(), name=name.strip(), uom=uom, lead_time_days=lead_time_days,
              plan_version=0, version=1)
    session.add(row)
    _flush_unique(session, f"SKU {sku_code}")
    audit.record(session, ctx, action="SKU_CREATED", entity_type="sku", entity_id=row.id, sku_id=row.id,
                 after=sku_dict(row))
    return row


def update_sku(session: Session, ctx: RequestContext, sku_id: int, *, expected_version: int, name: str = UNSET,
               uom: str | None = UNSET, lead_time_days: int | None = UNSET, is_active: bool = UNSET) -> Sku:
    row = lock_skus(session, [sku_id])[sku_id]
    check_version("sku", sku_id, expected_version, row.version)
    before = sku_dict(row)
    if name is not UNSET:
        if not name or not name.strip():
            raise ValidationFailed("name is required")
        row.name = name.strip()
    if uom is not UNSET:
        row.uom = uom
    if lead_time_days is not UNSET:
        if lead_time_days is not None and lead_time_days < 0:
            raise ValidationFailed("lead_time_days must be >= 0")
        row.lead_time_days = lead_time_days
    if is_active is not UNSET:
        row.is_active = is_active
    row.version += 1
    audit.record(session, ctx, action="SKU_UPDATED", entity_type="sku", entity_id=row.id, sku_id=row.id,
                 before=before, after=sku_dict(row))
    planning.recompute_sku(session, ctx, sku_id)
    return row


# --------------------------------------------------------------------------- customers


def create_customer(session: Session, ctx: RequestContext, *, name: str,
                    preferred_location_id: int | None = None) -> Customer:
    if not name.strip():
        raise ValidationFailed("name is required")
    if preferred_location_id is not None and session.get(LocationRow, preferred_location_id) is None:
        raise ValidationFailed(f"unknown location_id {preferred_location_id}")
    row = Customer(name=name.strip(), preferred_location_id=preferred_location_id, version=1)
    session.add(row)
    _flush_unique(session, f"customer {name}")
    audit.record(session, ctx, action="CUSTOMER_CREATED", entity_type="customer", entity_id=row.id,
                 after={"name": row.name, "preferred_location_id": preferred_location_id})
    return row

"""Time helpers: turn UTC instants into local calendar dates per location (RULES 2)."""
from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo

from .types import EngineConfig, Location


def location_tz(location: Location, config: EngineConfig) -> ZoneInfo:
    return ZoneInfo(location.timezone or config.default_tz)


def require_aware(value: datetime, name: str) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware (UTC), got naive {value!r}")


def local_date(instant: datetime, location: Location, config: EngineConfig) -> date:
    require_aware(instant, "instant")
    return instant.astimezone(location_tz(location, config)).date()


def local_today(now: datetime, location: Location, config: EngineConfig) -> date:
    return local_date(now, location, config)

"""Engine and session factory.

READ COMMITTED is required, not a preference. Under InnoDB's default REPEATABLE
READ, a transaction's plain SELECTs read the snapshot from its first read. A
request that waited on the SKU lock would then plan from data that was stale
before the lock was granted, missing what the previous holder just committed
(RULES 4.8, EC-A03). With READ COMMITTED, every statement sees the latest
committed data.
"""
from __future__ import annotations

import json
from datetime import date, datetime
from decimal import Decimal
from enum import Enum

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker


def _json_default(value):
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    raise TypeError(f"not JSON serializable: {type(value).__name__}")


def json_dumps(value) -> str:
    return json.dumps(value, default=_json_default, sort_keys=True)


def make_engine(url: str) -> Engine:
    return create_engine(
        url,
        isolation_level="READ COMMITTED",
        pool_pre_ping=True,
        json_serializer=json_dumps,
        connect_args={"init_command": "SET time_zone = '+00:00'"},
    )


def make_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, expire_on_commit=False, autoflush=True)

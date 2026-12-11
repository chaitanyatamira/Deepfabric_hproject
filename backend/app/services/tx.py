"""Run a unit of work in one transaction, retrying on MySQL deadlock (RULES 4.8)."""
from __future__ import annotations

from collections.abc import Callable
from typing import TypeVar

from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker

from . import locking
from .errors import DomainError

T = TypeVar("T")

DEADLOCK = 1213
LOCK_WAIT_TIMEOUT = 1205
MAX_ATTEMPTS = 3


class Unavailable(DomainError):
    status = 503
    code = "busy_retry_later"


def _mysql_code(exc: OperationalError) -> int | None:
    orig = getattr(exc, "orig", None)
    args = getattr(orig, "args", ())
    return args[0] if args and isinstance(args[0], int) else None


def run_in_transaction(factory: sessionmaker[Session], work: Callable[[Session], T]) -> T:
    for attempt in range(1, MAX_ATTEMPTS + 1):
        session = factory()
        try:
            result = work(session)
            session.commit()
            return result
        except OperationalError as exc:
            session.rollback()
            if _mysql_code(exc) in (DEADLOCK, LOCK_WAIT_TIMEOUT) and attempt < MAX_ATTEMPTS:
                continue
            if _mysql_code(exc) in (DEADLOCK, LOCK_WAIT_TIMEOUT):
                raise Unavailable("database busy; retry the request") from exc
            raise
        except BaseException:
            session.rollback()
            raise
        finally:
            locking.reset(session)
            session.close()
    raise AssertionError("unreachable")

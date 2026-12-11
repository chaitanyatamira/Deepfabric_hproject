"""Domain errors. The API layer maps `status` straight to the HTTP response."""
from __future__ import annotations

from typing import Any


class DomainError(Exception):
    status = 400
    code = "bad_request"

    def __init__(self, message: str, *, code: str | None = None, details: Any = None):
        super().__init__(message)
        self.message = message
        if code:
            self.code = code
        self.details = details


class NotFound(DomainError):
    status = 404
    code = "not_found"


class Conflict(DomainError):
    """State conflict: wrong status for the operation, duplicate business key, and so on."""

    status = 409
    code = "conflict"


class StaleVersion(Conflict):
    code = "stale_version"

    def __init__(self, entity: str, entity_id: int, expected: int, actual: int):
        super().__init__(
            f"{entity} {entity_id} is at version {actual}, request was based on version {expected}",
            details={"entity": entity, "id": entity_id, "expected_version": expected, "current_version": actual},
        )


class ValidationFailed(DomainError):
    status = 422
    code = "validation_failed"


def check_version(entity: str, entity_id: int, expected: int | None, actual: int) -> None:
    """Optimistic locking (RULES 10). `expected=None` is allowed only for idempotent operations."""
    if expected is not None and expected != actual:
        raise StaleVersion(entity, entity_id, expected, actual)

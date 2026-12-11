from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from app.services.errors import ValidationFailed


def patch_fields(body: BaseModel, *, nullable: set[str] = frozenset()) -> dict[str, Any]:
    """Only the fields the client sent, minus expected_version. Explicit null is rejected unless the field allows it."""
    fields = body.model_dump(exclude_unset=True, exclude={"expected_version"})
    bad = sorted(k for k, v in fields.items() if v is None and k not in nullable)
    if bad:
        raise ValidationFailed(f"these fields cannot be null: {', '.join(bad)}")
    return fields

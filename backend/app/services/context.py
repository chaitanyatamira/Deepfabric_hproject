from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime

from app.config import Settings, get_settings
from app.engine.clock import require_aware


@dataclass(frozen=True)
class RequestContext:
    """Who is acting, and when. `now` is injected so tests control the clock."""

    actor_id: int | None
    now: datetime = field(default_factory=lambda: datetime.now(UTC))
    request_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    ai_interaction_id: int | None = None
    settings: Settings = field(default_factory=get_settings)

    def __post_init__(self) -> None:
        require_aware(self.now, "RequestContext.now")

"""Request-scoped dependencies: auth, clock, context, sessions."""
from __future__ import annotations

import hashlib
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime

from fastapi import Depends, Header, Request
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.db.models import User
from app.services.context import RequestContext
from app.services.errors import DomainError

from .executor import Executor


class Unauthorized(DomainError):
    status = 401
    code = "unauthorized"


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def get_factory(request: Request) -> sessionmaker[Session]:
    return request.app.state.session_factory


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_executor(request: Request) -> Executor:
    return request.app.state.executor


def get_now() -> datetime:
    """Overridden in tests to pin the clock."""
    return datetime.now(UTC)


def get_session(factory: sessionmaker[Session] = Depends(get_factory)) -> Iterator[Session]:
    with factory() as session:
        yield session


def current_user(
    authorization: str | None = Header(None),
    factory: sessionmaker[Session] = Depends(get_factory),
) -> User:
    """Stub auth: `Authorization: Bearer <token>`, with the token's sha256 looked up in users."""
    if not authorization or not authorization.lower().startswith("bearer "):
        raise Unauthorized("missing bearer token")
    token = authorization.split(" ", 1)[1].strip()
    with factory() as s:
        user = s.scalar(select(User).where(User.api_token_hash == hash_token(token), User.is_active.is_(True)))
    if user is None:
        raise Unauthorized("invalid token")
    return user


def get_ctx(
    user: User = Depends(current_user),
    now: datetime = Depends(get_now),
    settings: Settings = Depends(get_settings),
    x_request_id: str | None = Header(None),
) -> RequestContext:
    return RequestContext(actor_id=user.id, now=now, request_id=(x_request_id or str(uuid.uuid4()))[:36],
                          settings=settings)


def get_llm(request: Request):
    """The model client for the configured provider; tests override this with a fake."""
    client = getattr(request.app.state, "llm", None)
    if client is None:
        settings: Settings = request.app.state.settings
        if settings.ai_provider == "nvidia":
            from app.ai.nvidia import NvidiaClient

            client = NvidiaClient(settings.ai_model, api_key=settings.nvidia_api_key)
        else:
            from app.ai.llm import ClaudeClient

            client = ClaudeClient(settings.ai_model, settings.ai_effort)
        request.app.state.llm = client
    return client

"""FastAPI application. Run with `uvicorn app.api.main:app --reload` from backend/."""
from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings, get_settings
from app.db.session import make_engine, make_session_factory
from app.services.errors import DomainError

from .executor import Executor, error_body
from .jobs import Replanner
from .routes import ai, catalog, exceptions, inventory, orders, receipts


def create_app(settings: Settings | None = None, session_factory: sessionmaker[Session] | None = None,
               *, background_jobs: bool = False) -> FastAPI:
    """`background_jobs` starts the periodic replan; only the served app turns it on, never tests."""
    settings = settings or get_settings()
    factory = session_factory or make_session_factory(make_engine(settings.database_url))

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        replanner = Replanner(factory, settings) if background_jobs else None
        if replanner:
            replanner.start()
        try:
            yield
        finally:
            if replanner:
                replanner.stop()

    app = FastAPI(
        lifespan=lifespan,
        title="Order Promising & Inventory Control Tower",
        version="1.0.0",
        description="Promise ship dates from on-hand and inbound supply, and act on exceptions. See RULES.md.",
    )
    app.state.settings = settings
    app.state.session_factory = factory
    app.state.executor = Executor(factory)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["Idempotent-Replayed"],
    )

    @app.exception_handler(DomainError)
    async def domain_error(_: Request, exc: DomainError) -> JSONResponse:
        return JSONResponse(error_body(exc), status_code=exc.status)

    @app.exception_handler(RequestValidationError)
    async def validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(
            {"error": {"code": "validation_failed", "message": "request validation failed",
                       "details": jsonable_encoder(exc.errors(), custom_encoder={Exception: str})}},
            status_code=422,
        )

    @app.exception_handler(IntegrityError)
    async def integrity_error(_: Request, exc: IntegrityError) -> JSONResponse:
        # Constraints that the services didn't catch first. The database still protected the data.
        return JSONResponse(
            {"error": {"code": "constraint_violation", "message": str(exc.orig.args[-1]) if exc.orig else str(exc)}},
            status_code=409,
        )

    @app.get("/api/v1/health", tags=["meta"])
    def health() -> dict:
        return {"status": "ok"}

    for module in (catalog, inventory, receipts, orders, exceptions, ai):
        app.include_router(module.router, prefix="/api/v1")
    return app


logging.getLogger("control_tower").setLevel(logging.INFO)
if not logging.getLogger("control_tower").handlers:
    _h = logging.StreamHandler()
    _h.setFormatter(logging.Formatter("%(levelname)s:     %(message)s"))
    logging.getLogger("control_tower").addHandler(_h)

app = create_app(background_jobs=True)

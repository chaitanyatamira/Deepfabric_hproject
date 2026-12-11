"""One path for every write request (RULES 8.5, 10).

    run(ctx, work)                      -> one transaction, retried on deadlock
    run(ctx, work, idem=...)            -> Idempotency-Key: claim, run, store response
    run(ctx, work, dry_run=True)        -> run, report plan changes, roll back

`work(session)` must return something JSON-serializable (built inside the
transaction), so the stored or replayed response is exactly what the first
request returned.

Idempotency flow:
  1. Claim: insert the key as IN_PROGRESS, in its own short transaction.
     - Already COMPLETED with the same body hash: replay the stored response.
     - Same key, different body: 422.
     - IN_PROGRESS and fresh: 409. IN_PROGRESS for over 60s (caller crashed): reclaim.
  2. Run the work, and mark the key COMPLETED in the same transaction,
     so the work and its stored response commit together.
  3. A domain error (4xx) is stored as the response; replays return the same
     error. Anything else releases the key so the client can retry.
"""
from __future__ import annotations

import hashlib
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.db.models import IdempotencyKey
from app.db.timeutil import from_db, to_db
from app.services import locking
from app.services.context import RequestContext
from app.services.errors import Conflict, DomainError, ValidationFailed
from app.services.tx import run_in_transaction

from . import views

KEY_TTL = timedelta(hours=24)
STALE_CLAIM = timedelta(seconds=60)


@dataclass(frozen=True)
class Idem:
    key: str
    method: str
    path: str
    request_hash: str

    @staticmethod
    def build(key: str | None, method: str, path: str, body: Any) -> Idem | None:
        if not key:
            return None
        if len(key) > 128:
            raise ValidationFailed("Idempotency-Key must be at most 128 characters")
        raw = body.model_dump_json() if hasattr(body, "model_dump_json") else repr(body)
        digest = hashlib.sha256(f"{method} {path}\n{raw}".encode()).hexdigest()
        return Idem(key, method, path, digest)


def error_body(exc: DomainError) -> dict:
    return {"error": {"code": exc.code, "message": exc.message, "details": jsonable_encoder(exc.details)}}


class Executor:
    def __init__(self, factory: sessionmaker[Session]):
        self.factory = factory

    def run(self, ctx: RequestContext, work: Callable[[Session], Any], *, idem: Idem | None = None,
            dry_run: bool = False, status_code: int = 200) -> JSONResponse:
        if dry_run:
            return self._dry_run(ctx, work)
        if idem is not None:
            replay = self._claim(ctx, idem)
            if replay is not None:
                return replay
        try:
            def tx(session: Session) -> Any:
                payload = jsonable_encoder(work(session))
                if idem is not None:
                    self._complete(session, ctx, idem, status_code, payload)
                return payload

            payload = run_in_transaction(self.factory, tx)
        except DomainError as exc:
            if idem is not None:
                run_in_transaction(self.factory, lambda s: self._complete(s, ctx, idem, exc.status, error_body(exc)))
            raise
        except BaseException:
            if idem is not None:
                run_in_transaction(self.factory, lambda s: self._release(s, ctx, idem))
            raise
        return JSONResponse(payload, status_code=status_code)

    # --------------------------------------------------------------- idempotency

    def _claim(self, ctx: RequestContext, idem: Idem) -> JSONResponse | None:
        def work(session: Session) -> JSONResponse | None:
            row = session.execute(
                select(IdempotencyKey)
                .where(IdempotencyKey.user_id == ctx.actor_id, IdempotencyKey.idem_key == idem.key)
                .with_for_update()
            ).scalar_one_or_none()
            now = ctx.now
            if row is None:
                session.add(IdempotencyKey(
                    user_id=ctx.actor_id, idem_key=idem.key, method=idem.method, path=idem.path,
                    request_hash=idem.request_hash, state="IN_PROGRESS", created_at=to_db(now),
                    expires_at=to_db(now + KEY_TTL)))
                session.flush()
                return None
            if from_db(row.expires_at) <= now:
                self._reset(row, idem, now)
                return None
            if row.request_hash != idem.request_hash:
                raise ValidationFailed("Idempotency-Key was already used with a different request",
                                       code="idempotency_key_reused")
            if row.state == "COMPLETED":
                return JSONResponse(row.response_body, status_code=row.response_status,
                                    headers={"Idempotent-Replayed": "true"})
            if from_db(row.created_at) + STALE_CLAIM < now:
                self._reset(row, idem, now)  # the first attempt died mid-flight
                return None
            raise Conflict("a request with this Idempotency-Key is still in progress",
                           code="idempotency_in_progress")

        try:
            return run_in_transaction(self.factory, work)
        except IntegrityError:
            # Two first-time claims raced on the primary key; the loser re-reads.
            return run_in_transaction(self.factory, work)

    @staticmethod
    def _reset(row: IdempotencyKey, idem: Idem, now) -> None:
        row.method, row.path, row.request_hash = idem.method, idem.path, idem.request_hash
        row.state, row.response_status, row.response_body = "IN_PROGRESS", None, None
        row.created_at, row.expires_at = to_db(now), to_db(now + KEY_TTL)

    @staticmethod
    def _complete(session: Session, ctx: RequestContext, idem: Idem, status: int, body: Any) -> None:
        row = session.execute(
            select(IdempotencyKey)
            .where(IdempotencyKey.user_id == ctx.actor_id, IdempotencyKey.idem_key == idem.key)
            .with_for_update()
        ).scalar_one()
        row.state, row.response_status, row.response_body = "COMPLETED", status, body

    @staticmethod
    def _release(session: Session, ctx: RequestContext, idem: Idem) -> None:
        session.execute(delete(IdempotencyKey).where(
            IdempotencyKey.user_id == ctx.actor_id, IdempotencyKey.idem_key == idem.key,
            IdempotencyKey.state == "IN_PROGRESS"))

    # --------------------------------------------------------------- dry run

    def _dry_run(self, ctx: RequestContext, work: Callable[[Session], Any]) -> JSONResponse:
        session = self.factory()
        try:
            result = jsonable_encoder(work(session))
            changes = plan_changes(self.factory, session)
            payload = jsonable_encoder({"dry_run": True, "result": result, "plan_changes": changes})
        finally:
            session.rollback()  # nothing persists, not even audit rows (EC-P10)
            locking.reset(session)
            session.close()
        return JSONResponse(payload)


def plan_changes(factory: sessionmaker[Session], session: Session) -> list[dict]:
    """Lines whose plan differs between `session` (uncommitted work) and the committed database.

    Only the SKUs `session` has locked can have changed. A second session, under READ COMMITTED,
    sees the state before this transaction.
    """
    session.flush()
    skus = set(locking.locked_skus(session))
    after = views.plan_snapshot(session, skus)
    with factory() as committed:
        before = views.plan_snapshot(committed, skus)
    changes = []
    for line_id in sorted(set(before) | set(after)):
        b, a = before.get(line_id), after.get(line_id)
        if b != a:
            ref = a or b
            changes.append({"line_id": line_id, "order_id": ref["order_id"], "order_number": ref["order_number"],
                            "sku_id": ref["sku_id"], "before": b, "after": a})
    return changes

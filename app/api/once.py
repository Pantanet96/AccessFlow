"""Writes that can be sent again without happening again.

With an `Idempotency-Key` header the first answer is stored and given back to
every repetition. The key is reserved before anything is done: a program that
lost the answer (timeout, restart) can ask again, and at worst it is told that
the outcome is not known.
"""
import hashlib
import threading
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import timedelta
from typing import Annotated

from fastapi import Depends, Header, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, delete, select

from app.api.deps import Caller, require_key
from app.api.errors import ApiError
from app.db import get_session
from app.models import ApiRequest, AppUser, utcnow
from app.services import api_keys

KEEP = timedelta(days=30)

_running: set[str] = set()
_lock = threading.Lock()


@dataclass
class Writer:
    session: Session
    owner: AppUser
    idempotency_key: str | None
    fingerprint: str


async def _fingerprint(request: Request) -> str:
    digest = hashlib.sha256(f"{request.method} {request.url.path}?{request.url.query}\n".encode())
    digest.update(await request.body())
    return digest.hexdigest()


def require_write(caller: Annotated[Caller, Depends(require_key)]) -> Caller:
    if caller.key.scope != api_keys.WRITE:
        raise ApiError(403, "read_only_key", "This key can only read")
    return caller


def writer(
    caller: Annotated[Caller, Depends(require_write)],
    session: Annotated[Session, Depends(get_session)],
    fingerprint: Annotated[str, Depends(_fingerprint)],
    idempotency_key: Annotated[str | None, Header(
        min_length=1, max_length=200,
        description="A value of yours for this one operation, e.g. the transaction id. Sending it "
                    "again gives the first answer back and does nothing, so two different "
                    "payments need two values, even with the same amount and day")] = None,
) -> Writer:
    return Writer(session, caller.owner, idempotency_key, fingerprint)


def dangerous(caller: Annotated[Caller, Depends(require_write)]) -> None:
    if not caller.key.allow_danger:
        raise ApiError(403, "not_allowed", "This key may not do what can't be undone")


@contextmanager
def _alone(what: str):
    """One write at a time on the same person. Refused, not queued: waiting
    requests would take the threads the site needs."""
    with _lock:
        if what in _running:
            raise ApiError(409, "busy", "Another change is running here, try again shortly",
                           {"Retry-After": "2"})
        _running.add(what)
    try:
        yield
    finally:
        with _lock:
            _running.discard(what)


def _again(w: Writer, row: ApiRequest) -> Response:
    if row.fingerprint != w.fingerprint:
        raise ApiError(422, "idempotency_key_reused",
                       "This Idempotency-Key was used for a different request")
    if row.status is None:
        raise ApiError(409, "outcome_unknown",
                       "The first request with this Idempotency-Key is running or was interrupted: "
                       "check what it did before sending it with another key")
    return Response(row.response, row.status, {"Idempotent-Replay": "true"}, "application/json")


def once(w: Writer, what: str, do: Callable[[], BaseModel]) -> Response:
    """Run `do` unless this request was already served. An ApiError from `do`
    must mean that nothing was done: its Idempotency-Key can be used again."""
    session = w.session
    with _alone(what):
        if w.idempotency_key is None:
            return JSONResponse(do().model_dump(mode="json"))
        find = select(ApiRequest).where(ApiRequest.idempotency_key == w.idempotency_key)
        if (row := session.exec(find).first()) is not None:
            return _again(w, row)
        session.exec(delete(ApiRequest).where(ApiRequest.created_at < utcnow() - KEEP))
        session.add(ApiRequest(idempotency_key=w.idempotency_key, fingerprint=w.fingerprint))
        try:
            session.commit()
        except IntegrityError:  # the same key on another person, at the same moment
            session.rollback()
            return _again(w, session.exec(find).one())
        try:
            answer = do().model_dump_json()
        except ApiError:
            session.rollback()
            session.delete(session.exec(find).one())
            session.commit()
            raise
        row = session.exec(find).one()
        row.status, row.response = 200, answer
        session.add(row)
        session.commit()
        return Response(answer, 200, media_type="application/json")

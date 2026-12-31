"""Keys for /api/v1: creation, lookup, revocation.

A key is 256 random bits, so a plain sha256 is enough to store it (nothing to
guess, unlike a password) and lets the lookup use an index.
"""
import hashlib
import re
import secrets
from datetime import datetime, timedelta

from sqlalchemy.exc import IntegrityError, OperationalError
from sqlmodel import Session, select

from app.models import ApiKey, AppUser, Role, utcnow
from app.services import audit

READ, WRITE = "ro", "rw"
# What the Settings page offers: name -> (scope, allow_danger).
ACCESS = {"ro": (READ, False), "rw": (WRITE, False), "danger": (WRITE, True)}
NAME_MAX = 40
EXPIRY_DAYS = (30, 90, 365)  # offered in Settings; 0 = no expiry
_TOUCH_EVERY = timedelta(minutes=1)
_FORMAT = re.compile(r"af_r[ow]_[A-Za-z0-9_-]{43}")


class KeyNameError(ValueError):
    """Name missing or already used."""


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def list_all(session: Session) -> list[ApiKey]:
    return list(session.exec(select(ApiKey).order_by(ApiKey.created_at, ApiKey.id)).all())


def create(session: Session, actor: AppUser, name: str, days: int = 0,
           access: str = "ro") -> tuple[ApiKey, str]:
    """(the key, its secret). The secret can't be read again later."""
    scope, danger = ACCESS[access]
    name = " ".join((name or "").split())[:NAME_MAX].strip()
    if not name or any(k.name.casefold() == name.casefold() for k in list_all(session)):
        raise KeyNameError(name)  # the name is what tells the keys apart in the log
    token = f"af_{scope}_{secrets.token_urlsafe(32)}"
    key = ApiKey(
        name=name, scope=scope, allow_danger=danger, prefix=token[:10], key_hash=_hash(token),
        created_by=actor.id,
        expires_at=utcnow() + timedelta(days=days) if days else None,
    )
    session.add(key)
    try:
        session.commit()
    except IntegrityError:  # a double click: the other request took the name
        session.rollback()
        raise KeyNameError(name) from None
    session.refresh(key)
    audit.record(session, actor.id, "create_api_key", "api_key", key.id,
                 {"name": name, "access": access})
    return key, token


def revoke(session: Session, actor: AppUser, key: ApiKey) -> None:
    key_id, name = key.id, key.name
    session.delete(key)
    session.commit()
    audit.record(session, actor.id, "revoke_api_key", "api_key", key_id, {"name": name})


def is_expired(key: ApiKey, now: datetime | None = None) -> bool:
    return key.expires_at is not None and key.expires_at <= (now or utcnow())


def find(session: Session, token: str) -> tuple[ApiKey, AppUser] | None:
    """The key and the account it acts for, or None if it doesn't open anything."""
    if not _FORMAT.fullmatch(token or ""):
        return None
    key = session.exec(select(ApiKey).where(ApiKey.key_hash == _hash(token))).first()
    if key is None or is_expired(key):
        return None
    owner = session.get(AppUser, key.created_by)
    if owner is None or not owner.is_active or owner.role != Role.superadmin:
        return None
    return key, owner


def touch(session: Session, key: ApiKey, ip: str) -> None:
    """Note when and from where it was used, at most once a minute."""
    now = utcnow()
    if key.last_used_at is not None and now - key.last_used_at < _TOUCH_EVERY:
        return
    key.last_used_at, key.last_used_ip = now, ip
    session.add(key)
    try:
        session.commit()
    except OperationalError:  # database busy: not worth failing the request
        session.rollback()

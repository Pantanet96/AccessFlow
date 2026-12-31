"""Who is calling. `require_key` runs before every route of the API."""
from dataclasses import dataclass

from fastapi import Depends, Request, Security
from fastapi.security import APIKeyHeader, HTTPAuthorizationCredentials, HTTPBearer
from sqlmodel import Session

from app import runtime_config
from app.api.errors import ApiError
from app.auth import throttle
from app.db import get_session
from app.models import ApiKey, AppUser
from app.services import api_keys, audit

_bearer = HTTPBearer(auto_error=False, description="A key from Settings > API")
_header = APIKeyHeader(name="X-API-Key", auto_error=False,
                       description="Same key, for tools that can't send Authorization")


@dataclass
class Caller:
    key: ApiKey
    owner: AppUser  # the superadmin who made the key: it acts in their name


def _retry(status: int, code: str, message: str, seconds: int) -> ApiError:
    return ApiError(status, code, message, {"Retry-After": str(seconds)})


def require_key(
    request: Request,
    bearer: HTTPAuthorizationCredentials | None = Security(_bearer),
    header: str | None = Security(_header),
    session: Session = Depends(get_session),
) -> Caller:
    if not runtime_config.api_enabled():
        raise ApiError(403, "api_disabled", "The API is off. Turn it on in Settings > API")
    token = bearer.credentials if bearer else (header or "")
    if not token:
        raise ApiError(401, "missing_key", "Send your key as 'Authorization: Bearer <key>'",
                       {"WWW-Authenticate": "Bearer"})
    ip = request.client.host if request.client else "unknown"
    found = api_keys.find(session, token)
    # The lock comes after the lookup: behind a proxy or a home router many
    # clients share an address, and a wrong key must not stop the good ones.
    if found is None:
        left, just_locked = throttle.api_wrong_key(ip)
        if just_locked:
            audit.record(session, None, "api_lockout", detail={"ip": ip, "lock_seconds": left})
        if left is not None:
            raise _retry(429, "too_many_attempts", "Too many requests with a wrong key", left)
        raise ApiError(401, "invalid_key", "Unknown, revoked or expired key",
                       {"WWW-Authenticate": "Bearer"})
    key, owner = found
    # What the MCP server asks on behalf of a request was counted with it.
    if not request.scope.get("from_mcp") and (wait := throttle.api_rate_limited(key.id)) is not None:
        raise _retry(429, "rate_limited",
                     f"Over {throttle.API_MAX_HITS} requests per minute with this key", wait)
    api_keys.touch(session, key, ip)
    session.info["api_key"] = key.name  # audit.record() writes it next to what was done
    return Caller(key, owner)

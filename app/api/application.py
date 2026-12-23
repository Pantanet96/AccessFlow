from fastapi import Depends, FastAPI

from app import __version__
from app.api import errors
from app.api.deps import require_key
from app.api.mcp import router as mcp_router
from app.api.read import router as read_router
from app.api.write import danger as danger_router, router as write_router

API_PREFIX = "/api/v1"

_ABOUT = """What AccessFlow knows (people, subscriptions, money, jobs) and, with a read and write key, its actions.

- Moments (`..._at`) are UTC. Days (`..._on`, `from`, `to`) are calendar days in the server's time zone (see `/me`).
- Amounts are in cents, in the currency given next to them.
- Lists take `limit` and `offset` and return `total`.
- Errors are `{"error": {"code": "...", "message": "..."}}`. On 429, and on 409 `busy`, wait the seconds in `Retry-After`.
- An error on a write means that nothing was done, except 409 `outcome_unknown` and 500.
- A write sent again with the same `Idempotency-Key` header gives the first answer back and does nothing. Payments and broadcasts require it."""


def create_api() -> FastAPI:
    api = FastAPI(
        title="AccessFlow API", version=__version__, description=_ABOUT,
        servers=[{"url": API_PREFIX}],
        docs_url=None, redoc_url=None, openapi_url=None,  # see /openapi.json below
        dependencies=[Depends(require_key)],
        generate_unique_id_function=lambda route: route.name,  # also the names of the MCP tools
    )
    errors.install(api)
    api.include_router(read_router)
    api.include_router(write_router)
    api.include_router(danger_router)
    api.include_router(mcp_router)

    @api.get("/openapi.json", include_in_schema=False)
    def openapi() -> dict:
        """The description of the API, for whoever has a key."""
        return api.openapi()

    return api

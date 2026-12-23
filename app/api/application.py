from fastapi import Depends, FastAPI

from app import __version__
from app.api import errors
from app.api.deps import require_key
from app.api.read import router as read_router

API_PREFIX = "/api/v1"

_ABOUT = """Read what AccessFlow knows: people, subscriptions, money, jobs.

- Moments (`..._at`) are UTC. Days (`..._on`, `from`, `to`) are calendar days in the server's time zone (see `/me`).
- Amounts are in cents, in the currency given next to them.
- Lists take `limit` and `offset` and return `total`.
- Errors are `{"error": {"code": "...", "message": "..."}}`. On 429 wait the seconds in `Retry-After`."""


def create_api() -> FastAPI:
    api = FastAPI(
        title="AccessFlow API", version=__version__, description=_ABOUT,
        servers=[{"url": API_PREFIX}],
        docs_url=None, redoc_url=None, openapi_url=None,  # see /openapi.json below
        dependencies=[Depends(require_key)],
    )
    errors.install(api)
    api.include_router(read_router)

    @api.get("/openapi.json", include_in_schema=False)
    def openapi() -> dict:
        """The description of the API, for whoever has a key."""
        return api.openapi()

    return api

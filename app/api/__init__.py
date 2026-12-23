"""The REST API: an application of its own, mounted at /api/v1.

Apart from the site on purpose: it never reads the session cookie (so it needs
no CSRF check), answers errors as JSON, and every route goes through
`deps.require_key`, which is set on the application and not route by route.
"""
from app.api.application import API_PREFIX, create_api

__all__ = ["API_PREFIX", "create_api"]

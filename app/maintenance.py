"""Closes the site for a moment while the database is replaced.

A pure ASGI wrapper, not an http middleware: its count of running requests also
covers their background tasks (a broadcast still going out writes to the db).
In-process state: enough for the single-worker container.
"""
import threading
from contextlib import contextmanager

from app.i18n import N_, detect_locale, translate

_PAGE = """<!DOCTYPE html><html lang="{lang}"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="refresh" content="5"><title>AccessFlow</title></head>
<body style="font-family:sans-serif;background:#161311;color:#eae1dc;display:grid;
place-items:center;min-height:90vh;text-align:center"><p>{text}</p></body></html>"""

_TEXT = N_("Maintenance in progress: the page reloads by itself in a few seconds.")

_cond = threading.Condition()
_active = 0
_closed = False


@contextmanager
def closed(timeout: float):
    """Refuse new requests and wait for the running ones, except the caller's.
    Yields False if some are still going after `timeout` seconds."""
    global _closed
    with _cond:
        _closed = True
    try:
        with _cond:
            quiet = _cond.wait_for(lambda: _active <= 1, timeout)
        yield quiet
    finally:
        with _cond:
            _closed = False


class MaintenanceGate:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        global _active
        # The health probe must keep answering, or Docker restarts the container
        # halfway through.
        if scope["type"] != "http" or scope["path"] == "/healthz" \
                or scope["path"].startswith("/static/"):
            return await self.app(scope, receive, send)
        with _cond:
            refuse = _closed
            if not refuse:
                _active += 1
        if refuse:
            return await self._refuse(scope, receive, send)
        try:
            await self.app(scope, receive, send)
        finally:
            with _cond:
                _active -= 1
                _cond.notify_all()

    @staticmethod
    async def _refuse(scope, receive, send):
        from starlette.requests import Request
        from starlette.responses import HTMLResponse, JSONResponse

        if scope["path"].startswith("/api/"):
            return await JSONResponse(
                {"error": {"code": "maintenance", "message": "A backup is being restored, try again shortly"}},
                status_code=503, headers={"Retry-After": "5", "Cache-Control": "no-store"},
            )(scope, receive, send)
        locale = detect_locale(Request(scope))
        text = translate(_TEXT, locale)
        await HTMLResponse(
            _PAGE.format(lang=locale, text=text), status_code=503,
            headers={"Retry-After": "5", "Cache-Control": "no-store"},
        )(scope, receive, send)

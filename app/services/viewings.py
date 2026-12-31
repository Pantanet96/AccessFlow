"""Who watched what, from the program that records it (Tautulli or Tracearr).

Each source is a module with test(cfg) and read(cfg, sections, since), and answers
with the same Reading, so nothing else needs to know which one is in use. They
only read, and only through the few calls listed in their module.
"""
import logging
from typing import NamedTuple

import httpx

from app import runtime_config

log = logging.getLogger("pum.viewings")

NAMES = {"tautulli": "Tautulli", "tracearr": "Tracearr"}

# Tautulli's own rule for a viewing that counts: seen to the end, or two minutes.
MIN_SECONDS = 120
DONE_PERCENT = 85


class ViewingsError(RuntimeError):
    """kind: unreachable, key, answer, other_server. `detail` is shown and
    stored: never the key or the text of an exception."""

    def __init__(self, kind: str, detail: str = ""):
        super().__init__(f"{kind} {detail}".strip())
        self.kind, self.detail = kind, detail


class Account(NamedTuple):
    id: str  # of the source; for Tautulli and Plex it is the Plex account
    plex_id: str
    email: str
    username: str
    last_at: int | None  # last viewing ever; None = none, or see `Reading.last_seen`
    kept: bool = True  # False = the source was told not to keep this person's history


class Play(NamedTuple):
    account: str
    at: int
    library: str | None  # key of the Plex section; None = not in one any more
    title: str  # the film, or the series of an episode
    episode: str | None  # None = a film
    done: bool


class Reading(NamedTuple):
    accounts: list[Account]
    plays: list[Play]


def number(value, default: int = 0) -> int:
    try:
        return int(float(value))
    except (TypeError, ValueError, OverflowError):
        return default


def client(timeout: float = 60) -> httpx.Client:
    # No redirects: the key would follow them to another address.
    return httpx.Client(timeout=timeout, follow_redirects=False)


def request(http: httpx.Client, method: str, url: str, **kwargs) -> httpx.Response:
    """The response, or a ViewingsError without anything of the request in it."""
    try:
        return http.request(method, url, **kwargs)
    except httpx.TimeoutException:
        raise ViewingsError("unreachable", "timeout") from None
    except (httpx.HTTPError, httpx.InvalidURL) as exc:
        raise ViewingsError("unreachable", type(exc).__name__) from None


def enabled() -> bool:
    return bool(runtime_config.viewings_config()["source"])


def name() -> str:
    return NAMES.get(runtime_config.viewings_config()["source"], "")


def _module(source: str):
    from app.services import tautulli_service, tracearr_service

    return {"tautulli": tautulli_service, "tracearr": tracearr_service}[source]


def test() -> str:
    """Name of the Plex server the source watches. ViewingsError if it can't be used."""
    cfg = runtime_config.viewings_config()
    return _module(cfg["source"]).test(cfg)


def read(sections: list[str], since: int) -> Reading:
    """The viewings of these Plex sections from `since` on."""
    cfg = runtime_config.viewings_config()
    return _module(cfg["source"]).read(cfg, sections, since)


def check_server(plex_id: str = "", plex_name: str = "") -> None:
    """The source must watch the server AccessFlow manages: the libraries are
    matched by number, and those of another server would match by chance."""
    mine = runtime_config.plex_config()
    if plex_id and mine.get("server_id"):
        if plex_id != mine["server_id"]:
            raise ViewingsError("other_server", plex_name)

"""Viewings from Tracearr (2.7 and later), through its public API, which only reads."""
import time
from datetime import datetime, timezone

from app import runtime_config
from app.services.viewings import (
    DONE_PERCENT, MIN_SECONDS, Account, Play, Reading, ViewingsError, client, number, request,
)

PAUSE = 0.3  # its limit is 240 requests a minute, unless the owner changed it
ROWS, MAX_PAGES = 100, 600
MAX_WAIT = 60  # seconds, when it says to slow down


def _get(http, cfg: dict, path: str, **params) -> dict:
    for attempt in range(4):
        resp = request(http, "GET", f"{cfg['url']}/api/v2/public/{path}", params=params,
                       headers={"Authorization": f"Bearer {cfg['api_key']}"})
        if resp.status_code != 429 or attempt == 3:
            break
        time.sleep(min(MAX_WAIT, max(1, number(resp.headers.get("Retry-After"), MAX_WAIT))))
    if resp.status_code in (401, 403):
        raise ViewingsError("key")
    try:
        body = resp.json()
    except ValueError:
        body = None
    if resp.status_code != 200 or not isinstance(body, dict) or not isinstance(body.get("data"), list):
        raise ViewingsError("answer", f"HTTP {resp.status_code}")
    return body


def _pages(http, cfg: dict, path: str, **params) -> list[dict]:
    out, cursor = [], None
    for _ in range(MAX_PAGES):
        time.sleep(PAUSE)
        body = _get(http, cfg, path, pageSize=ROWS, **params, **({"cursor": cursor} if cursor else {}))
        out += body["data"]
        cursor = (body.get("meta") or {}).get("nextCursor")
        if not cursor:
            break
    return out


def _server(http, cfg: dict) -> tuple[str, str]:
    """(id, name) of the Plex server AccessFlow manages. Tracearr can hold several
    and doesn't tell Plex's own identifier: with more than one, the name decides."""
    plex = [s for s in _get(http, cfg, "servers")["data"] if s.get("server_type") == "plex"]
    if len(plex) > 1:
        mine = runtime_config.plex_config().get("server_name") or ""
        names = ", ".join(str(s.get("server_name")) for s in plex)
        plex = [s for s in plex if str(s.get("server_name")).casefold() == mine.casefold()]
        if len(plex) != 1:
            raise ViewingsError("other_server", names)
    if not plex:
        raise ViewingsError("other_server")
    return str(plex[0]["server_id"]), str(plex[0].get("server_name") or "")


def test(cfg: dict) -> str:
    with client(timeout=15) as http:
        return _server(http, cfg)[1]


def _at(value) -> int:
    try:
        moment = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return 0
    return int(moment.replace(tzinfo=moment.tzinfo or timezone.utc).timestamp())


def _play(row: dict, sections: set[str]) -> Play | None:
    episode = row.get("media_type") == "episode"
    if not episode and row.get("media_type") != "movie":
        return None
    library = str(row["library_id"]) if row.get("library_id") else None
    if library is not None and library not in sections:
        return None
    done = row.get("watched") is True or number(row.get("percent_complete")) >= DONE_PERCENT
    if not done and number(row.get("duration_ms")) < MIN_SECONDS * 1000:
        return None
    title = row.get("grandparent_rating_key") if episode else row.get("rating_key")
    account, at = (row.get("user") or {}).get("id"), _at(row.get("started_at"))
    if not (account and at and title):
        return None
    return Play(str(account), at, library, str(title),
                str(row.get("rating_key") or "") if episode else None, done)


def read(cfg: dict, sections: list[str], since: int) -> Reading:
    wanted = set(sections)
    with client() as http:
        server, _name = _server(http, cfg)
        # Of any kind: music is no play here, but it says who still uses the server.
        rows = _pages(http, cfg, "history", server_id=server,
                      since=datetime.fromtimestamp(since, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
        last: dict[str, int] = {}
        for row in rows:
            who = str((row.get("user") or {}).get("id") or "")
            last[who] = max(last.get(who, 0), _at(row.get("started_at")))
        accounts = []
        for u in _pages(http, cfg, "users"):
            here = next((a for a in u.get("accounts") or ()
                         if a.get("server_id") == server and not a.get("removed_at")), None)
            if here is None:
                continue
            uid = str(u["id"])
            if uid not in last:  # before the window, or never
                time.sleep(PAUSE)
                older = _get(http, cfg, "history", server_id=server, user_id=uid, pageSize=1)["data"]
                last[uid] = _at(older[0].get("started_at")) if older else 0
            accounts.append(Account(
                id=uid, plex_id=str(here.get("external_user_id") or u.get("plex_account_id") or ""),
                email=str(u.get("email") or ""), username=str(here.get("username") or ""),
                last_at=last[uid] or None))
        plays = [play for row in rows if (play := _play(row, wanted))]
    return Reading(accounts, plays)

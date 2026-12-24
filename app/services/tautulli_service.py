"""Viewings from Tautulli. Its key can also change and delete things, so what may
be asked is listed here. The key goes in the header (2.18 and later) and in the
form (before), never in the address, which ends up in logs."""
import time
from datetime import datetime

from app.services.viewings import (
    DONE_PERCENT, MIN_SECONDS, Account, Play, Reading, ViewingsError,
    check_server, client, number, request,
)

ALLOWED = {"get_server_info", "get_users", "get_users_table", "get_history"}
PAUSE = 0.5  # between requests: it may be busy recording
ROWS, MAX_PAGES = 1000, 60


def _ask(http, cfg: dict, cmd: str, **params):
    if cmd not in ALLOWED:
        raise ValueError(cmd)
    resp = request(http, "POST", f"{cfg['url']}/api/v2", headers={"X-Api-Key": cfg["api_key"]},
                   data={"apikey": cfg["api_key"], "cmd": cmd, **params})
    try:
        body = resp.json()["response"]
        result, message, data = body["result"], str(body.get("message") or ""), body.get("data")
    except (ValueError, KeyError, TypeError, AttributeError):
        raise ViewingsError("answer", f"HTTP {resp.status_code}") from None
    if result == "success":
        return data
    if resp.status_code in (401, 403) or "apikey" in message.lower():
        raise ViewingsError("key")
    raise ViewingsError("answer", cmd)


def _server(http, cfg: dict) -> str:
    info = _ask(http, cfg, "get_server_info")
    if not isinstance(info, dict):
        raise ViewingsError("answer", "get_server_info")
    label = str(info.get("pms_name") or "")
    check_server(str(info.get("pms_identifier") or ""), label)
    return label


def test(cfg: dict) -> str:
    with client(timeout=15) as http:
        return _server(http, cfg)


def _rows(http, cfg: dict, cmd: str, **params) -> list[dict]:
    """Every row of a paged table."""
    out = []
    for page in range(MAX_PAGES):
        time.sleep(PAUSE)
        data = _ask(http, cfg, cmd, start=page * ROWS, length=ROWS, **params)
        if not isinstance(data, dict) or not isinstance(data.get("data"), list):
            raise ViewingsError("answer", cmd)
        out += data["data"]
        if len(data["data"]) < ROWS:
            break
    return out


def _play(row: dict, section: str) -> Play | None:
    done = (number(row.get("percent_complete")) >= DONE_PERCENT
            or str(row.get("watched_status")) in ("1", "1.0"))
    # "duration" up to 2.8.
    if not done and number(row.get("play_duration", row.get("duration"))) < MIN_SECONDS:
        return None
    episode = row.get("media_type") == "episode"
    title = row.get("grandparent_rating_key") if episode else row.get("rating_key")
    account, at = str(row.get("user_id") or ""), number(row.get("started") or row.get("date"))
    if not (account and at and title):
        return None
    return Play(account, at, section, str(title),
                str(row.get("rating_key") or "") if episode else None, done)


def read(cfg: dict, sections: list[str], since: int) -> Reading:
    # A day before: Tautulli counts from midnight in its own time zone.
    after = datetime.fromtimestamp(since - 86400).strftime("%Y-%m-%d")
    with client() as http:
        _server(http, cfg)
        time.sleep(PAUSE)
        users = _ask(http, cfg, "get_users")
        if not isinstance(users, list):
            raise ViewingsError("answer", "get_users")
        last = {str(r.get("user_id")): number(r.get("last_seen")) or None
                for r in _rows(http, cfg, "get_users_table")}
        accounts = [
            Account(id=str(u["user_id"]), plex_id=str(u["user_id"]), email=str(u.get("email") or ""),
                    username=str(u.get("username") or ""), last_at=last.get(str(u["user_id"])),
                    kept=bool(number(u.get("keep_history"), 1)))
            for u in users if number(u.get("user_id"))  # 0 = Tautulli's "Local"
        ]
        plays = [
            play for section in sections
            for row in _rows(http, cfg, "get_history", section_id=section, after=after,
                             grouping=1, include_activity=0)
            if (play := _play(row, section)) and play.at >= since
        ]
    return Reading(accounts, plays)

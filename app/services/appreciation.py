"""How much the contents are appreciated, 0-100, and who has stopped watching.

Once a day: read the viewings, calculate, keep the results. Pages only read what
was kept. The viewings themselves are not stored.

The score is a weighted average of four parts, each 0-100, over the last 90 days:
  watch  of the people with access, how many watched something
  back   in how many of the 13 weeks each of them came back
  goon   of what each one started, how much they went on with (a film to its end,
         at least three episodes of a series)
  fresh  of the titles added 30-120 days ago, how many somebody watched since
Everybody counts the same, however much they watch. For a single library `watch`
is only shown: a library for children is not worse because few people have some.
"""
import json
import logging
import time
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import NamedTuple

from sqlmodel import Session, select

from app.models import Appreciation, AppUser, Invite, InviteStatus, Plan, local_date, utcnow
from app.services import access_service, job_runs, plex_service, settings_store, viewings
from app.services import users as users_svc

log = logging.getLogger("pum.appreciation")

DAY = 86400
WINDOW, WEEKS = 90, 13
WEIGHTS = {"watch": 30, "back": 20, "goon": 30, "fresh": 20}
MIN_PEOPLE = 5  # with fewer, one person moves everything
MIN_TITLES = 5
JUST_STARTED = 14  # days before something left halfway counts as given up
LOOK_BACK = 30  # what was started just before the window belongs to it
NEW_FROM, NEW_TO = 120, 30  # a title needs a month to be found
PAST_WEEKS = 13  # calculated backwards, so the trend is there from the first day
HISTORY = PAST_WEEKS * 7 + WINDOW + LOOK_BACK + 4
IDLE_CHOICES = (30, 60, 90, 180)
IDLE_DAYS = 60
CHANGE = 10  # points: less is chance
LEFT_OUT = "appreciation_left_out"  # setting: ids of the automatic accounts of the last calculation


# ---- The calculation (no database, no network) ----

def _new_titles(added: list[tuple[str, int]], end: int) -> dict[str, int]:
    """{title: when it came}; a series with new episodes is new again."""
    out: dict[str, int] = {}
    for title, at in added:
        if end - NEW_FROM * DAY <= at < end - NEW_TO * DAY:
            out[title] = min(at, out.get(title, at))
    return out


def _went_on(plays: list[viewings.Play], start: int, end: int) -> list[bool]:
    """Of the titles one person watched, which they went on with."""
    titles = defaultdict(list)
    for p in plays:
        titles[p.title].append(p)
    out = []
    for ps in titles.values():
        if not any(p.at >= start for p in ps):
            continue
        ok = (len({p.episode for p in ps}) >= 3 if ps[0].episode is not None
              else any(p.done for p in ps))
        if ok or min(p.at for p in ps) < end - JUST_STARTED * DAY:
            out.append(ok)
    return out


def _weeks(seconds: int) -> int:
    """Of the 13, those somebody who came `seconds` ago has been here for."""
    return max(1, min(WEEKS, -(-seconds // (7 * DAY))))


def score(plays: list[viewings.Play], people: set[int], added: list[tuple[str, int]], end: int,
          library: bool = False, joined: dict[int, int] | None = None) -> dict:
    """The columns of Appreciation as they were at `end`. `plays` are of `people` only.
    `joined` says when they came, for those of whom it is known."""
    joined = joined or {}
    start = end - WINDOW * DAY
    by_person = defaultdict(list)
    for p in plays:
        if start - LOOK_BACK * DAY <= p.at < end:
            by_person[p.account].append(p)
    now = {who: [p for p in ps if p.at >= start] for who, ps in by_person.items()}
    now = {who: ps for who, ps in now.items() if ps}
    # Not there yet, or still looking around.
    people = {who for who in people if who in now or joined.get(who, 0) < end - JUST_STARTED * DAY}

    parts: dict[str, float] = {}
    if people:
        parts["watch"] = len(now) / len(people)
    if now:
        parts["back"] = sum(
            min(1, len({(end - p.at - 1) // (7 * DAY) for p in ps}) / _weeks(end - joined.get(who, 0)))
            for who, ps in now.items()) / len(now)
    shares = [sum(v) / len(v) for who in now if (v := _went_on(by_person[who], start, end))]
    if shares:
        parts["goon"] = sum(shares) / len(shares)
    new = _new_titles(added, end)
    if len(new) >= MIN_TITLES:
        seen = {p.title for p in plays if p.title in new and new[p.title] <= p.at < end}
        parts["fresh"] = len(seen) / len(new)

    enough = len(now) >= MIN_PEOPLE and {"back", "goon"} <= parts.keys()
    weights = {k: w for k, w in WEIGHTS.items() if k in parts and not (library and k == "watch")}
    total = sum(parts[k] * w for k, w in weights.items())
    return {
        "score": round(100 * total / sum(weights.values())) if enough else None,
        **{k: round(100 * parts[k]) if k in parts else None for k in WEIGHTS},
        "people": len(people), "watchers": len(now),
        "plays": sum(len(ps) for ps in now.values()), "new_titles": len(new),
    }


# ---- Once a day ----

class _Person(NamedTuple):
    id: int
    plex_id: str
    email: str
    username: str
    access: bool
    libraries: frozenset[str]  # titles; empty = all of them
    joined: int = 0  # 0 = not known: found on Plex, there since who knows when


def has_access(user: AppUser) -> bool:
    """Can watch right now, and is not the owner of the server."""
    return bool(
        user.is_active and not user.access_suspended and user.plex_removed_at is None
        and (user.plex_email or user.plex_account_id) and not plex_service.is_owner(user.plex_email))


def invited(session: Session) -> set[str]:
    """Emails of who came with an invite: for them, created_at is when they came."""
    return {e.strip().lower() for e in session.exec(
        select(Invite.email).where(Invite.status == InviteStatus.accepted)).all()}


def _came_with(user: AppUser, invites: set[str]) -> bool:
    return (user.plex_email or "").strip().lower() in invites


def counts(user: AppUser) -> bool:
    """Has access and is a person: whose viewings, or lack of them, mean something."""
    return has_access(user) and not user.is_automatic


def _everybody(session: Session) -> list[_Person]:
    invites = invited(session)
    return [
        _Person(u.id, u.plex_account_id or "", (u.plex_email or "").strip().lower(),
                (u.plex_username or "").strip().lower(), ok := counts(u),
                frozenset(access_service.libraries_for(session, u)) if ok else frozenset(),
                int(u.created_at.replace(tzinfo=timezone.utc).timestamp()) if _came_with(u, invites) else 0)
        for u in session.exec(select(AppUser)).all()
    ]


def _match(people: list[_Person], accounts: list[viewings.Account]) -> dict[int, viewings.Account]:
    """{user id: their account there}: by Plex account, else by email, else by username."""
    out: dict[int, viewings.Account] = {}
    taken: set[str] = set()
    for mine, theirs in (("plex_id", "plex_id"), ("email", "email"), ("username", "username")):
        index = defaultdict(list)
        for a in accounts:
            if a.id not in taken and (value := getattr(a, theirs).strip().lower()):
                index[value].append(a)
        for p in people:
            # Two accounts with the same name: rather nobody than the wrong one.
            if p.id not in out and len(found := index.get(getattr(p, mine), ())) == 1:
                if found[0].id not in taken:
                    out[p.id] = found[0]
                    taken.add(found[0].id)
    return out


def _moment(at: int) -> datetime:
    return datetime.fromtimestamp(at, timezone.utc).replace(tzinfo=None)


def refresh(session: Session) -> str | None:
    """Read, calculate and store. Outcome as for every job (job_runs.run)."""
    if not viewings.enabled():
        return job_runs.SKIPPED
    now = int(time.time())
    since = now - HISTORY * DAY
    people = _everybody(session)
    left_out = json.dumps(sorted(session.exec(select(AppUser.id).where(AppUser.is_automatic)).all()))
    # Reading takes minutes. A transaction left open would hold back the others,
    # and could not write any more once they had written.
    session.rollback()
    try:
        sections = [s for s in plex_service.list_sections(force=True)
                    if s.get("type") in ("movie", "show")]
        added = {s["key"]: plex_service.added_since(s, since) for s in sections}
    except plex_service.PlexNotConnected:
        job_runs.report("plex_not_connected")
        return job_runs.FAILED
    except Exception as exc:  # noqa: BLE001 - yesterday's results stay
        log.warning("viewings: Plex did not respond: %s", job_runs.describe(exc))
        job_runs.report("viewings_plex", type(exc).__name__)
        return job_runs.FAILED
    try:
        reading = viewings.read([s["key"] for s in sections], since)
    except viewings.ViewingsError as exc:
        job_runs.report(f"viewings_{exc.kind}", " ".join(filter(None, (viewings.name(), exc.detail))))
        return job_runs.FAILED

    accounts = _match(people, reading.accounts)
    owner_of = {a.id: uid for uid, a in accounts.items()}
    counted = {p.id for p in people if p.access and p.id in accounts and accounts[p.id].kept}
    plays = [p._replace(account=owner_of[p.account]) for p in reading.plays
             if owner_of.get(p.account) in counted]
    _store_last(session, {uid: a for uid, a in accounts.items() if a.kept})
    # Others left out than last time: the past again too, or the trend would
    # jump only because of a tick.
    again = left_out != (settings_store.get_value(session, LEFT_OUT) or "[]")
    _store_scores(session, sections, plays, [p for p in people if p.id in counted], added, now, again)
    session.commit()
    if again:
        settings_store.set_value(session, LEFT_OUT, left_out)
    return None


def _store_last(session: Session, accounts: dict[int, viewings.Account]) -> None:
    for user in session.exec(select(AppUser)).all():
        account = accounts.get(user.id)
        # None again when they are not known there any more: better unknown than old.
        user.viewings_checked_at = utcnow() if account else None
        if account and account.last_at:
            # Never backwards: another source may have started recording later.
            user.last_viewed_at = max(_moment(account.last_at), user.last_viewed_at or datetime.min)
        session.add(user)


def _store_scores(session, sections, plays, people, added, now, again=False) -> None:
    whole = {s["title"] for s in sections}
    joined = {p.id: p.joined for p in people if p.joined}
    for p in plays:  # they may have had access before the invite
        if p.at < joined.get(p.account, 0):
            joined[p.account] = p.at
    views = [("", "", plays, {p.id for p in people}, [t for v in added.values() for t in v])]
    for s in sections:
        # Only who has it now: somebody may have lost it after watching.
        who = {p.id for p in people if s["title"] in (p.libraries or whole)}
        views.append((s["key"], s["title"],
                      [p for p in plays if p.library == s["key"] and p.account in who], who, added[s["key"]]))
    today = local_date(utcnow())
    kept = defaultdict(set)
    for row in session.exec(select(Appreciation).where(
            Appreciation.day >= today - timedelta(days=PAST_WEEKS * 7 + 3))).all():
        if again or row.day == today:
            session.delete(row)  # calculated again
        else:
            kept[row.library].add(row.day)
    session.flush()
    for key, title, theirs, who, new in views:
        for week in range(PAST_WEEKS + 1):
            day = today - timedelta(days=7 * week)
            if week and any(abs((day - d).days) <= 3 for d in kept[key]):
                continue
            session.add(Appreciation(
                day=day, library=key, title=title,
                **score(theirs, who, new, now - 7 * week * DAY, library=bool(key), joined=joined)))


# ---- For the pages and the API ----

def _change(now: Appreciation, rows: list[Appreciation]) -> int | None:
    """Points since the 90 days before, which this window doesn't touch."""
    if now.score is None:
        return None
    target = now.day - timedelta(days=WINDOW)
    near = [r for r in rows if r.score is not None and abs((r.day - target).days) <= 7]
    return now.score - min(near, key=lambda r: abs((r.day - target).days)).score if near else None


def latest(session: Session) -> dict | None:
    """{total, change, libraries: [{row, change}], history: [rows of the total], trend}
    of the last calculation, or None if there was none."""
    total = session.exec(select(Appreciation).where(Appreciation.library == "")
                         .order_by(Appreciation.day.desc())).first()
    if total is None:
        return None
    by_library = defaultdict(list)
    for r in session.exec(select(Appreciation).where(
            Appreciation.day >= total.day - timedelta(days=365)).order_by(Appreciation.day)).all():
        by_library[r.library].append(r)
    libraries = [{"row": rows[-1], "change": _change(rows[-1], rows)}
                 for key, rows in by_library.items() if key and rows[-1].day == total.day]
    return {
        "total": total, "change": _change(total, by_library[""]), "history": by_library[""],
        "trend": weekly([r for r in by_library[""] if r.score is not None]),
        "libraries": sorted(libraries, key=lambda x: (x["row"].score is None, -(x["row"].score or 0),
                                                      x["row"].title.casefold())),
    }


def weekly(rows: list[Appreciation]) -> list[Appreciation]:
    """A point a week, back from the last one: the past was filled week by week,
    then there is a row a day, and in a chart they would be equally far apart."""
    out: list[Appreciation] = []
    for row in reversed(rows):
        if not out or (out[-1].day - row.day).days >= 7:
            out.append(row)
    return out[::-1]


def idle_since(user: AppUser, days: int, today: date, invites: set[str]) -> bool:
    """With access, known to the source, and without a viewing for `days` days.
    `invites`: see invited(); who came less than `days` days ago had no time to."""
    if not counts(user) or user.viewings_checked_at is None:
        return False
    last = user.last_viewed_at or (user.created_at if _came_with(user, invites) else None)
    return last is None or (today - local_date(last)).days >= days


def idle(session: Session, viewer: AppUser, days: int = IDLE_DAYS) -> list[dict]:
    """Who has access and stopped watching, longest first; after them who never
    watched. Only the people `viewer` looks after."""
    today = local_date(utcnow())
    invites = invited(session)
    people = [u for u in users_svc.list_users_for(session, viewer) if idle_since(u, days, today, invites)]
    info, _ = users_svc.subscription_info(session, [u.id for u in people])
    plans = {p.id: p for p in session.exec(select(Plan)).all()}
    return [
        {"user": u, "info": info.get(u.id),
         "plan": plans.get(info[u.id]["plan_id"]) if u.id in info else None,
         "days": (today - local_date(u.last_viewed_at)).days if u.last_viewed_at else None}
        for u in sorted(people, key=lambda u: (
            u.last_viewed_at is None, u.last_viewed_at or u.created_at, u.real_name.casefold()))
    ]


def unknown(session: Session, viewer: AppUser) -> list[AppUser]:
    """With access, but the source doesn't know them or keeps no history of them."""
    return [u for u in users_svc.list_users_for(session, viewer)
            if counts(u) and u.viewings_checked_at is None]


def automatic(session: Session, viewer: AppUser) -> list[AppUser]:
    """With access, and left out because a program uses them."""
    return [u for u in users_svc.list_users_for(session, viewer) if has_access(u) and u.is_automatic]

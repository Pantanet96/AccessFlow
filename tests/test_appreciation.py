"""Viewings from Tautulli or Tracearr: the score, who stopped watching, the pages."""
import json
import re
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs

import httpx
import pytest
from sqlmodel import select

from app import runtime_config, scheduler
from app.models import (
    Appreciation, AppUser, AuditLog, Invite, InviteStatus, Plan, Role, Subscription, local_date, local_noon, utcnow,
)
from app.services import appreciation as ap
from app.services import job_runs, plex_service, settings_store, tautulli_service, tracearr_service, viewings
from app.services.viewings import Account, Play

DAY = 86400
NOW = 1_800_000_000
KEY = "k" * 32
SECTIONS = [{"key": "1", "title": "Film", "type": "movie"}, {"key": "2", "title": "Serie", "type": "show"},
            {"key": "3", "title": "Musica", "type": "artist"}]


def _film(who, days, title, done=True):
    return Play(who, NOW - int(days * DAY), "1", str(title), None, done)


def _episode(who, days, title, episode):
    return Play(who, NOW - int(days * DAY), "2", str(title), str(episode), True)


# ---- The score, on numbers that can be checked by hand ----

def test_everybody_watching_every_week_to_the_end():
    plays = [_film(u, w * 7 + 1, 100 + w) for u in range(8) for w in range(13)]
    s = ap.score(plays, set(range(10)), [], NOW)
    assert (s["watch"], s["back"], s["goon"], s["fresh"]) == (80, 100, 100, None)
    assert s["score"] == round((30 * 80 + 20 * 100 + 30 * 100) / 80) == 92  # no new titles: left out
    assert (s["people"], s["watchers"], s["plays"]) == (10, 8, 104)
    # The same for one library: who doesn't open it is shown and doesn't count.
    s = ap.score(plays, set(range(10)), [], NOW, library=True)
    assert (s["watch"], s["score"]) == (80, 100)


def test_going_on_is_a_film_to_the_end_or_three_episodes():
    plays = []
    for u in range(5):
        plays += [_film(u, 20, 1), _film(u, 20, 2, done=False)]
        plays += [_episode(u, 40 - e, 3, 900 + e) for e in range(3)]  # gone on with
        plays += [_episode(u, 40, 4, 950), _episode(u, 39, 4, 950)]  # the same one twice: given up
        plays += [_episode(u, 3, 5, 960)]  # started now: too early to tell
        plays += [_film(u, 200, 6, done=False)]  # not in these 90 days
    added = [(str(t), NOW - 60 * DAY) for t in (1, 2, 7, 8, 9)] + [("4", NOW - 35 * DAY)]
    s = ap.score(plays, set(range(10)), added, NOW)
    # New: six, of which 1 and 2 were watched; 4 was watched before it was added again.
    assert (s["watch"], s["goon"], s["fresh"], s["new_titles"]) == (50, 50, 33, 6)


def test_a_series_begun_before_the_window_is_not_given_up():
    """Three episodes, two of them in the 30 days before."""
    plays = [_episode(u, d, 3, 900 + d) for u in range(5) for d in (100, 95, 80)]
    assert ap.score(plays, set(range(5)), [], NOW)["goon"] == 100


def test_too_few_people_or_nobody():
    few = [_film(u, 1, 1) for u in range(4)]
    assert ap.score(few, set(range(4)), [], NOW)["score"] is None
    empty = ap.score([], set(), [], NOW)
    assert (empty["score"], empty["watch"], empty["people"]) == (None, None, 0)
    assert ap.score([], {1, 2}, [], NOW)["watch"] == 0


def test_every_person_counts_the_same():
    """One who watches all day doesn't hide four who give everything up."""
    plays = [_film(0, 30 + n % 40, n) for n in range(500)]
    plays += [_film(u, 40, 1000 + u, done=False) for u in range(1, 5)]
    assert ap.score(plays, set(range(5)), [], NOW)["goon"] == 20


def test_who_just_came_is_not_held_against_the_server():
    old = [_film(u, w * 7 + 1, 100 + w) for u in range(5) for w in range(13)]
    came = {8: NOW - 20 * DAY, 9: NOW - 3 * DAY}  # 9 is still looking around
    new = [_film(8, d, 200 + d) for d in (1, 8, 15)]
    s = ap.score(old + new, {0, 1, 2, 3, 4, 8, 9}, [], NOW, joined=came)
    assert (s["people"], s["watch"], s["back"], s["score"]) == (6, 100, 100, 100)
    # Three weeks earlier neither was there.
    s = ap.score(old + new, {0, 1, 2, 3, 4, 8, 9}, [], NOW - 21 * DAY, joined=came)
    assert (s["people"], s["watch"]) == (5, 100)
    # After two weeks without watching anything, they count.
    s = ap.score(old + new, {0, 1, 2, 3, 4, 8, 9}, [], NOW + 12 * DAY, joined=came)
    assert (s["people"], s["watchers"]) == (7, 6)


def test_the_trend_has_a_point_a_week_whatever_was_kept():
    today = local_date(utcnow())
    rows = [Appreciation(day=today - timedelta(days=d), score=50) for d in (*range(65, 30, -7), *range(29, -1, -1))]
    days = [(today - r.day).days for r in ap.weekly(rows)]
    assert days == [65, 58, 51, 44, 37, 28, 21, 14, 7, 0]


def test_matching_by_account_then_email_then_name_never_on_a_doubt():
    def person(id_, plex="", email="", name=""):
        return ap._Person(id_, plex, email, name, True, frozenset())

    def account(id_, email="", name=""):
        return Account(id_, id_, email, name, None)

    people = [person(1, plex="70", email="x@y.it"), person(2, email="b@y.it"), person(3, name="carla"),
              person(4, name="twin"), person(5, plex="99", name="ghost"), person(6)]
    accounts = [account("70"), account("71", "X@y.it"), account("72", "B@Y.it "), account("73", name="Carla"),
                account("74", name="twin"), account("75", name="twin"), account("76")]
    assert {k: a.id for k, a in ap._match(people, accounts).items()} == {1: "70", 2: "72", 3: "73"}


# ---- The two sources, behind a fake of their API ----

class FakeTautulli:
    def __init__(self, users, history, key=KEY, server="srv"):
        self.users, self.history, self.key, self.server, self.asked = users, history, key, server, []

    def __call__(self, request):
        q = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
        self.asked.append((str(request.url), q["cmd"]))
        if q["apikey"] != self.key or request.headers["X-Api-Key"] != self.key:
            return httpx.Response(401, json={"response": {"result": "error", "message": "Invalid apikey"}})
        start, length = int(q.get("start", 0)), int(q.get("length", 0))
        data = {
            "get_server_info": lambda: {"pms_identifier": self.server, "pms_name": "Casa"},
            "get_users": lambda: self.users,
            "get_users_table": lambda: {"data": self.users[start:start + length]},
            "get_history": lambda: {"data": [
                r for r in self.history if r["section_id"] == q["section_id"]][start:start + length]},
        }[q["cmd"]]()
        return httpx.Response(200, json={"response": {"result": "success", "message": None, "data": data}})


class FakeTracearr:
    """Pages of the size asked, with a cursor, and a "slow down" along the way."""
    servers = [{"server_id": "s1", "server_name": "Casa", "server_type": "plex"},
               {"server_id": "s2", "server_name": "Jelly", "server_type": "jellyfin"}]

    def __init__(self, users, history, key=KEY):
        self.users, self.history, self.key, self.asked, self.busy = users, history, key, [], 1

    def __call__(self, request):
        q, path = dict(request.url.params), request.url.path.removeprefix("/api/v2/public/")
        self.asked.append((str(request.url), path))
        if request.headers["Authorization"] != f"Bearer {self.key}":
            return httpx.Response(401, json={"message": "Invalid API key"})
        if path == "history" and self.busy:
            self.busy -= 1
            return httpx.Response(429, headers={"Retry-After": "7"}, json={})
        rows = {"servers": self.servers, "users": self.users, "history": self.history}[path]
        if path == "history":
            assert q["server_id"] == "s1"
            rows = [r for r in rows if r["started_at"] >= q.get("since", "")
                    and q.get("user_id") in (None, r["user"]["id"])]
        start, size = int(q.get("cursor", 0)), int(q.get("pageSize", 25))
        more = str(start + size) if start + size < len(rows) else None
        return httpx.Response(200, json={"data": rows[start:start + size], "meta": {"nextCursor": more}})


@pytest.fixture
def connect(db_session, monkeypatch):
    """connect(source, fake): the settings saved, and `fake` answering at the address."""
    waits = []
    monkeypatch.setattr(tautulli_service.time, "sleep", waits.append)

    def _connect(source, fake):
        for name, value in (("source", source), ("url", "http://seen.lan:8181"), ("api_key", KEY)):
            settings_store.set_value(db_session, f"viewings_{name}", value)
        monkeypatch.setattr(viewings, "client", lambda timeout=60: httpx.Client(
            transport=httpx.MockTransport(fake)))
        for module in (tautulli_service, tracearr_service):
            monkeypatch.setattr(module, "client", viewings.client)
        fake.waits = waits
        return fake
    return _connect


def _tautulli_row(user, days, title, section="1", **more):
    at = int(time.time()) - int(days * DAY)
    return {"user_id": user, "section_id": section, "date": at, "started": at, "media_type": "movie",
            "rating_key": title, "grandparent_rating_key": "", "percent_complete": 95,
            "watched_status": 1, "play_duration": 6000, **more}


def _tautulli_user(user, **more):
    return {"user_id": user, "username": f"u{user}", "email": f"u{user}@example.com", "is_active": 1,
            "is_admin": 0, "keep_history": 1, "last_seen": None, **more}


def test_tautulli_reads_only_what_is_allowed_and_never_shows_the_key(connect, monkeypatch):
    monkeypatch.setattr(tautulli_service, "ROWS", 2)
    show = {"media_type": "episode", "section_id": "2", "grandparent_rating_key": 50}
    fake = connect("tautulli", FakeTautulli(
        [_tautulli_user(0), _tautulli_user(7, last_seen=1_700_000_000), _tautulli_user(8, keep_history=0)],
        [_tautulli_row(7, 1, 100), _tautulli_row(7, 2, 101, percent_complete=3, watched_status=0),
         _tautulli_row(7, 3, 102, percent_complete=3, watched_status=0, play_duration=119),
         _tautulli_row(7, 400, 103), _tautulli_row(7, 4, 501, **show)]))
    assert viewings.test() == "Casa"
    got = viewings.read(["1", "2"], int(time.time()) - 100 * DAY)
    assert [(a.id, a.last_at, a.kept) for a in got.accounts] == [("7", 1_700_000_000, True), ("8", None, False)]
    assert [(p.title, p.episode, p.library, p.done) for p in got.plays] == [
        ("100", None, "1", True), ("101", None, "1", False), ("50", "501", "2", True)]
    assert {cmd for _url, cmd in fake.asked} == tautulli_service.ALLOWED
    assert not any(KEY in url for url, _cmd in fake.asked)
    with pytest.raises(ValueError):
        tautulli_service._ask(None, {}, "delete_all_library_history")


def _tracearr_row(user, days, title, library="1", **more):
    at = datetime.now(timezone.utc) - timedelta(days=days)
    return {"user": {"id": user}, "started_at": at.strftime("%Y-%m-%dT%H:%M:%S.000Z"), "media_type": "movie",
            "rating_key": str(title), "grandparent_rating_key": None, "library_id": library,
            "duration_ms": 6_000_000, "percent_complete": 95.8, "watched": True, **more}


def _tracearr_user(id_, plex, **more):
    return {"id": id_, "username": id_, "email": None, "plex_account_id": None, "accounts": [
        {"server_id": "s2", "external_user_id": "guid", "username": "j", "removed_at": None},
        {"server_id": "s1", "external_user_id": plex, "username": f"u{plex}", "removed_at": None}], **more}


def test_tracearr_pages_waits_when_told_and_finds_old_viewings(connect, monkeypatch):
    monkeypatch.setattr(tracearr_service, "ROWS", 2)
    gone = _tracearr_user("d", "10")
    gone["accounts"][1]["removed_at"] = "2026-01-01T00:00:00.000Z"
    fake = connect("tracearr", FakeTracearr(
        [_tracearr_user("a", "7"), _tracearr_user("b", "8"), _tracearr_user("c", "9"), gone],
        [_tracearr_row("a", 1, 100), _tracearr_row("a", 2, 101, watched=False, percent_complete=3),
         _tracearr_row("a", 3, 102, watched=False, percent_complete=3, duration_ms=119_000),
         _tracearr_row("a", 4, 501, "2", media_type="episode", grandparent_rating_key="50"),
         _tracearr_row("a", 5, 900, media_type="track"), _tracearr_row("a", 6, 104, None),
         _tracearr_row("a", 6, 105, "77"), _tracearr_row("b", 300, 106)]))
    assert viewings.test() == "Casa"
    got = viewings.read(["1", "2"], int(time.time()) - 100 * DAY)
    assert [(p.title, p.episode, p.library, p.done) for p in got.plays] == [
        ("100", None, "1", True), ("101", None, "1", False), ("50", "501", "2", True), ("104", None, None, True)]
    ago = [(a.plex_id, a.last_at and round((time.time() - a.last_at) / DAY)) for a in got.accounts]
    assert ago == [("7", 1), ("8", 300), ("9", None)]
    assert 7 in fake.waits and not any(KEY in url for url, _path in fake.asked)


def test_tracearr_two_accounts_of_one_person_stay_two(connect):
    """Tracearr can join them; here they are two people, with their own access."""
    both = {"id": "a", "username": "a", "email": "a@example.com", "plex_account_id": None, "accounts": [
        {"server_id": "s1", "server_user_id": f"su{n}", "external_user_id": n, "username": f"u{n}",
         "removed_at": None} for n in ("7", "8", "9")]}
    connect("tracearr", FakeTracearr([both], [
        _tracearr_row("a", 1, 100) | {"user": {"id": "a", "server_user_id": "su7"}},
        _tracearr_row("a", 300, 101) | {"user": {"id": "a", "server_user_id": "su8"}}]))
    got = viewings.read(["1"], int(time.time()) - 100 * DAY)
    ago = {a.plex_id: a.last_at and round((time.time() - a.last_at) / DAY) for a in got.accounts}
    assert ago == {"7": 1, "8": 300, "9": None}
    assert [p.account for p in got.plays] == [a.id for a in got.accounts if a.plex_id == "7"]


def test_tracearr_with_more_plex_servers_goes_by_name(connect, db_session, monkeypatch):
    fake = connect("tracearr", FakeTracearr([], []))
    monkeypatch.setattr(fake, "servers", [
        {"server_id": "s0", "server_name": "Altro", "server_type": "plex"},
        {"server_id": "s1", "server_name": "casa", "server_type": "plex"}], raising=False)
    with pytest.raises(viewings.ViewingsError, match="other_server Altro, casa"):
        viewings.test()
    settings_store.set_value(db_session, "plex_server_name", "Casa")
    assert viewings.test() == "casa"
    monkeypatch.setattr(fake, "servers", [FakeTracearr.servers[1]])
    with pytest.raises(viewings.ViewingsError, match="^other_server$"):
        viewings.test()


def _raise(request):
    raise httpx.ConnectError(f"cannot reach {request.url} with {request.headers}")


@pytest.mark.parametrize("source", ["tautulli", "tracearr"])
@pytest.mark.parametrize("answer, kind", [
    (_raise, "unreachable"),
    (lambda r: httpx.Response(302, headers={"Location": "https://evil.example/"}), "answer"),
    (lambda r: httpx.Response(200, text="<html>a login page</html>"), "answer"),
    (lambda r: httpx.Response(200, json=["?"]), "answer"),
    (lambda r: httpx.Response(200, json={"response": None, "data": None}), "answer"),
    (lambda r: httpx.Response(404, json={"message": "no such route"}), "answer"),
    (lambda r: httpx.Response(403, json={"response": {"result": "error"}, "message": "no"}), "key"),
])
def test_every_wrong_answer_is_named_without_the_key(connect, source, answer, kind):
    class Fake:
        def __call__(self, request):
            return answer(request)
    connect(source, Fake())
    with pytest.raises(viewings.ViewingsError) as caught:
        viewings.test()
    assert caught.value.kind == kind and KEY not in str(caught.value) and caught.value.__cause__ is None


def test_viewings_of_another_server_are_refused(connect, db_session):
    connect("tautulli", FakeTautulli([], [], server="another"))
    settings_store.set_value(db_session, "plex_server_id", "srv")
    with pytest.raises(viewings.ViewingsError, match="other_server Casa"):
        viewings.read(["1"], 0)


# ---- Added titles, from Plex ----

def test_added_titles_come_from_plex_in_pages(monkeypatch):
    from xml.etree import ElementTree
    asked = []

    class Server:
        def query(self, path, headers=None, timeout=None):
            asked.append(path)
            start, size = (int(headers[f"X-Plex-Container-{k}"]) for k in ("Start", "Size"))
            items = "".join(f'<Video ratingKey="{n}" grandparentRatingKey="{n % 2}" addedAt="{1000 - n}"/>'
                            for n in range(10)[start:start + size]) + '<Video ratingKey="x"/>' * (start > 7)
            return ElementTree.fromstring(f"<MediaContainer>{items}</MediaContainer>")
    monkeypatch.setattr(plex_service, "_account_and_server", lambda: (None, Server()))
    monkeypatch.setattr(plex_service, "_PAGE", 3)
    assert plex_service.added_since(SECTIONS[0], 996) == [(str(n), 1000 - n) for n in range(5)]
    assert len(asked) == 2 and "type=1&" in asked[0]  # it stops where the old ones begin
    assert plex_service.added_since(SECTIONS[1], 998) == [("0", 1000), ("1", 999), ("0", 998)]
    assert "type=4&" in asked[-1]
    assert len(plex_service.added_since(SECTIONS[0], 1)) == 10


# ---- Once a day ----

@pytest.fixture
def server(db_session, monkeypatch):
    """Eight people on Plex: six watch, one stopped, one never did."""
    monkeypatch.setattr(plex_service, "list_sections", lambda force=False: SECTIONS)
    monkeypatch.setattr(plex_service, "added_since", lambda s, since: [
        (str(100 + n), int(time.time()) - 60 * DAY) for n in range(6)] if s["key"] == "1" else [])
    people = [AppUser(role=Role.user, real_name=f"Person {n}", plex_username=f"u{n}",
                      plex_email=f"u{n}@example.com", plex_account_id=str(n)) for n in range(1, 9)]
    db_session.add_all(people)
    db_session.commit()
    return people


def _history():
    rows = [_tautulli_row(u, w * 7 + 1, 100 + w % 3) for u in range(1, 7) for w in range(26)]
    return rows + [_tautulli_row(7, 100, 100), _tautulli_row(50, 1, 100)]


def _users():
    now = int(time.time())
    return ([_tautulli_user(u, last_seen=now - DAY) for u in range(1, 7)]
            + [_tautulli_user(7, last_seen=now - 100 * DAY), _tautulli_user(8), _tautulli_user(50, last_seen=now)])


def _run(session):
    scheduler.run_job_now("viewings")
    session.expire_all()
    return job_runs.last_run(session, "viewings")


def test_the_job_keeps_scores_and_last_viewings_not_the_viewings(connect, db_session, server):
    connect("tautulli", FakeTautulli(_users(), _history()))
    assert _run(db_session)["status"] == "ok"
    result = ap.latest(db_session)
    total = result["total"]
    assert (total.people, total.watchers, total.watch, total.back, total.goon, total.fresh) == (8, 6, 75, 100, 100, 50)
    assert total.score == round((30 * 75 + 20 * 100 + 30 * 100 + 20 * 50) / 100) == 82
    assert [x["row"].title for x in result["libraries"]] == ["Film", "Serie"]  # music is not judged
    assert [x["row"].score for x in result["libraries"]] == [round((20 * 100 + 30 * 100 + 20 * 50) / 70), None]
    assert len(result["history"]) == 14 and result["change"] is not None  # there from the first day
    last = {u.real_name: u.last_viewed_at and (utcnow() - u.last_viewed_at).days for u in server}
    assert (last["Person 1"], last["Person 7"], last["Person 8"]) == (1, 100, None)
    assert all(u.viewings_checked_at for u in server)

    # Again on the same day: calculated again, nothing twice.
    assert _run(db_session)["status"] == "ok"
    assert len(db_session.exec(select(Appreciation)).all()) == 14 * 3


def test_days_missed_are_filled_and_the_past_is_not_rewritten(connect, db_session, server):
    connect("tautulli", FakeTautulli(_users(), _history()))
    today = local_date(utcnow())
    db_session.add(Appreciation(day=today - timedelta(days=22), title="", score=11))
    db_session.commit()
    _run(db_session)
    days = {(today - r.day).days: r.score for r in ap.latest(db_session)["history"]}
    assert days[22] == 11 and 21 not in days and {0, 7, 14, 28, 91} <= set(days)


def test_who_has_no_access_or_no_history_is_left_out(connect, db_session, server):
    server[0].access_suspended = True
    server[1].is_active = False
    server[2].plex_removed_at = utcnow()
    db_session.add_all(server)
    db_session.commit()
    settings_store.set_value(db_session, "plex_account_email", "U4@example.com")  # the owner
    users = _users()
    users[4]["keep_history"] = 0
    connect("tautulli", FakeTautulli(users, _history()))
    _run(db_session)
    assert (ap.latest(db_session)["total"].people, ap.latest(db_session)["total"].watchers) == (3, 1)
    boss = db_session.exec(select(AppUser).where(AppUser.role == Role.superadmin)).one()
    assert [u.real_name for u in ap.unknown(db_session, boss)] == ["Person 5"]


def test_who_was_invited_lately_is_not_called_absent(connect, db_session, server):
    boss = db_session.exec(select(AppUser).where(AppUser.role == Role.superadmin)).one()
    db_session.add(Invite(email="U8@example.com", real_name="Person 8", token="t8",
                          status=InviteStatus.accepted, created_by=boss.id))
    db_session.commit()
    connect("tautulli", FakeTautulli(_users(), _history()))
    _run(db_session)
    names = lambda days: [r["user"].real_name for r in ap.idle(db_session, boss, days)]  # noqa: E731
    assert names(60) == ["Person 7"] and names(180) == []
    assert ap.latest(db_session)["total"].people == 7
    server[7].created_at = utcnow() - timedelta(days=61)
    db_session.add(server[7])
    db_session.commit()
    assert names(60) == ["Person 7", "Person 8"] and names(90) == ["Person 7"]


def _left_out(session, user, on=True):
    user.is_automatic = on
    session.add(user)
    session.commit()


def test_an_automatic_account_is_nowhere_in_the_appreciation(connect, db_session, server):
    boss = db_session.exec(select(AppUser).where(AppUser.role == Role.superadmin)).one()
    connect("tautulli", FakeTautulli(_users(), _history()))
    _run(db_session)
    before = {r.day: r.people for r in ap.latest(db_session)["history"]}
    assert set(before.values()) == {8}
    _left_out(db_session, server[0])  # watches
    _left_out(db_session, server[7])  # never watched
    assert [u.real_name for u in ap.idle(db_session, boss, 60) for u in [u["user"]]] == ["Person 7"]
    assert [u.real_name for u in ap.automatic(db_session, boss)] == ["Person 1", "Person 8"]
    _run(db_session)
    total = ap.latest(db_session)["total"]
    assert (total.people, total.watchers) == (6, 5)
    # The past too, or the trend would jump because of a tick.
    assert {r.day: r.people for r in ap.latest(db_session)["history"]} == dict.fromkeys(before, 6)
    db_session.refresh(server[0])
    assert server[0].last_viewed_at  # still on their page


def test_the_past_is_calculated_again_only_when_who_is_left_out_changes(connect, db_session, server):
    connect("tautulli", FakeTautulli(_users(), _history()))
    _run(db_session)

    def spoil():
        row = ap.latest(db_session)["history"][3]
        day, row.score = row.day, 1
        db_session.add(row)
        db_session.commit()
        _run(db_session)
        return next(r.score for r in ap.latest(db_session)["history"] if r.day == day)
    assert spoil() == 1
    _left_out(db_session, server[7])
    assert spoil() > 1
    assert spoil() == 1
    _left_out(db_session, server[7], on=False)
    assert spoil() > 1


def test_a_failed_reading_does_not_forget_that_the_past_is_to_be_redone(connect, db_session, server):
    connect("tautulli", FakeTautulli(_users(), _history()))
    _run(db_session)
    _left_out(db_session, server[7])
    connect("tautulli", FakeTautulli(_users(), _history(), key="other"))
    assert _run(db_session)["status"] == "failed"
    connect("tautulli", FakeTautulli(_users(), _history()))
    _run(db_session)
    assert {r.people for r in ap.latest(db_session)["history"]} == {7}


def test_libraries_are_judged_by_who_has_them(connect, db_session, server):
    server[0].shared_libraries = json.dumps(["Serie"])
    db_session.add(server[0])
    db_session.commit()
    connect("tautulli", FakeTautulli(_users(), _history()))
    _run(db_session)
    rows = {x["row"].title: (x["row"].watchers, x["row"].people) for x in ap.latest(db_session)["libraries"]}
    # The first one watched films until the library was taken away: not "6 of 7" with them in.
    assert rows == {"Film": (5, 7), "Serie": (0, 8)}


def test_a_failure_leaves_yesterday_and_says_why(connect, db_session, server, monkeypatch):
    connect("tautulli", FakeTautulli(_users(), _history()))
    _run(db_session)
    before = ap.latest(db_session)["total"].score
    connect("tautulli", FakeTautulli(_users(), _history(), key="other"))
    run = _run(db_session)
    assert run["status"] == "failed" and run["problems"][0]["kind"] == "viewings_key"
    assert run["problems"][0]["details"] == ["Tautulli"] and ap.latest(db_session)["total"].score == before

    def down(section, since):
        raise ConnectionError("https://1-2-3-4.plex.direct/?X-Plex-Token=secret")
    monkeypatch.setattr(plex_service, "added_since", down)
    run = _run(db_session)
    assert run["problems"][0]["kind"] == "viewings_plex" and "secret" not in str(run)


def test_off_does_nothing(db_session, server, monkeypatch):
    monkeypatch.setattr(viewings, "client", lambda timeout=60: pytest.fail("asked something"))
    assert _run(db_session)["status"] == "skipped"
    assert ap.latest(db_session) is None


def test_every_problem_has_a_text():
    assert {f"viewings_{k}" for k in ("unreachable", "key", "answer", "other_server", "plex")} <= set(job_runs.KINDS)


def test_changing_source_never_moves_a_last_viewing_back(connect, db_session, server):
    connect("tautulli", FakeTautulli(_users(), _history()))
    _run(db_session)
    connect("tracearr", FakeTracearr([_tracearr_user("x", "1"), _tracearr_user("y", "7")],
                                     [_tracearr_row("y", 2, 100)]))
    _run(db_session)
    assert (utcnow() - server[0].last_viewed_at).days == 1 and (utcnow() - server[6].last_viewed_at).days == 2
    assert server[7].viewings_checked_at is None  # Tracearr doesn't know them


# ---- Pages ----

@pytest.fixture
def ready(connect, db_session, server, client, login_as):
    connect("tautulli", FakeTautulli(_users(), _history()))
    _run(db_session)
    boss = db_session.exec(select(AppUser).where(AppUser.role == Role.superadmin)).one()
    boss.locale = "en"
    db_session.add(boss)
    db_session.commit()
    login_as(client, boss.id)
    client.cookies.set("locale", "en")
    return boss


def _text(resp):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", resp.text))


def test_the_page_tells_the_score_and_who_stopped(client, db_session, server, ready):
    plan = db_session.exec(select(Plan).where(Plan.slug == "bronze")).one()
    db_session.add(Subscription(user_id=server[6].id, plan_id=plan.id,
                                expiry_at=local_noon(local_date(utcnow()) + timedelta(days=9))))
    db_session.commit()
    page = client.get("/appreciation")
    text = _text(page)
    assert page.status_code == 200 and "82 out of 100" in text
    assert "People with access: 8. Of these, 6 watched something." in text
    idle = text[text.index("Not watching for a while"):]
    assert "Person 7" in idle and "100 days ago" in idle and "Bronze Yes, 5.00" in idle.replace("€", "")
    assert idle.index("Person 7") < idle.index("Person 8") and "Never" in idle and "Person 1 " not in idle
    longer = _text(client.get("/appreciation?days=180"))
    assert "Person 7" not in longer and "Person 8" in longer
    assert client.get("/appreciation?days=abc").status_code == 200
    assert 'href="/appreciation"' in client.get("/users").text


def test_without_a_source_there_is_no_menu_entry_and_the_page_says_what_to_do(client, db_session, ready):
    client.post("/settings/viewings", data={"source": ""})
    assert 'href="/appreciation"' not in client.get("/users").text
    text = _text(client.get("/appreciation"))
    assert "connect Tautulli or Tracearr" in text and "out of 100" not in text


def test_too_few_people_is_said_not_shown_as_a_number(client, db_session, ready):
    for row in db_session.exec(select(Appreciation)).all():
        row.score, row.watchers = None, 3
        db_session.add(row)
    db_session.commit()
    text = _text(client.get("/appreciation"))
    assert "at least 5 people" in text and "Now: 3" in text and "None" not in text


def test_who_can_see_it(client, db_session, server, ready, login_as):
    helper = AppUser(role=Role.moderator, real_name="Helper")
    db_session.add(helper)
    db_session.commit()
    server[6].manager_id = helper.id
    db_session.add(server[6])
    db_session.commit()
    login_as(client, helper.id)
    assert client.get("/appreciation").status_code == 403
    assert client.post("/appreciation/refresh").status_code == 403
    assert "Last viewing" in _text(client.get(f"/users/{server[6].id}/subscription"))  # their own people
    login_as(client, server[6].id)
    assert client.get("/appreciation").status_code == 403
    assert "Last viewing" not in _text(client.get(f"/users/{server[6].id}/subscription"))  # not about oneself


@pytest.mark.parametrize("button", ["/appreciation/refresh", "/settings/jobs/viewings/run"])
def test_read_now(client, db_session, ready, button):
    db_session.execute(Appreciation.__table__.delete())
    db_session.commit()
    resp = client.post(button, follow_redirects=False)
    assert resp.headers["location"] == "/appreciation?started=1"
    assert "82 out of 100" in _text(client.get("/appreciation"))
    assert "Reading the viewings from Tautulli" in _text(client.get("/appreciation?started=1"))
    with scheduler._locks["viewings"]:
        assert "Reading the viewings from Tautulli" in _text(client.get("/appreciation"))


def test_the_person_page(client, server, ready):
    assert "Last viewing: Never" in _text(client.get(f"/users/{server[7].id}/subscription"))


# ---- Settings ----

def test_marking_an_automatic_account(client, db_session, server, ready, login_as):
    target = server[7].id
    url = f"/users/{target}/subscription"
    page = client.get(url).text
    assert 'name="automatic"' in page and "used by a program, not by a person" in page.lower()
    assert "Automatic accounts left out" not in _text(client.get("/appreciation"))
    for _twice in range(2):
        assert client.post(f"/users/{target}/automatic", data={"automatic": "1"},
                           follow_redirects=False).headers["location"] == url
    assert re.search(r'name="automatic" value="1" checked', client.get(url).text)
    text = _text(client.get("/appreciation"))
    assert "Automatic accounts left out: 1" in text and "(1)" in text  # Person 7 is still there
    client.post(f"/users/{target}/automatic", data={})
    db_session.expire_all()
    assert not db_session.get(AppUser, target).is_automatic
    done = [a.action for a in db_session.exec(select(AuditLog)).all() if a.action.startswith("automatic")]
    assert done == ["automatic_on", "automatic_off"]
    assert "marked as an automatic account" in _text(client.get("/audit"))
    # Not for who can't see the page either.
    moderator = AppUser(role=Role.moderator, real_name="Mod", plex_email="mod@example.com")
    db_session.add(moderator)
    db_session.commit()
    server[7].manager_id = moderator.id
    db_session.add(server[7])
    db_session.commit()
    login_as(client, moderator.id)
    assert 'name="automatic"' not in client.get(url).text
    assert client.post(f"/users/{target}/automatic", data={"automatic": "1"}).status_code == 403


def _save(client, **data):
    return client.post("/settings/viewings", data={
        "source": "tautulli", "url": "http://seen.lan:8181/", "api_key": "", **data})


def test_saving_tests_at_once_and_never_gives_the_key_back(client, db_session, ready):
    fine = _save(client)
    assert "Tautulli answers. Plex server: Casa" in _text(fine) and KEY not in fine.text
    assert runtime_config.viewings_config()["api_key"] == KEY  # blank keeps it
    assert "rejects this key" in _text(_save(client, api_key="wrong"))
    assert runtime_config.viewings_config()["api_key"] == "wrong"
    for row in db_session.exec(select(AuditLog).where(AuditLog.action == "settings_viewings")).all():
        assert KEY not in (row.detail or "") and "wrong" not in (row.detail or "")
    assert "updated the viewings settings" in client.get("/audit").text


@pytest.mark.parametrize("data, why", [
    ({"url": "http://elsewhere.lan"}, "Enter the API key too"),  # not the old key to a new place
    ({"source": "tracearr"}, "Enter the API key too"),
    ({"url": "seen.lan:8181"}, "must start with http"),
    ({"url": "file:///etc/passwd", "api_key": "x"}, "must start with http"),
    ({"url": "http://me:pass@seen.lan", "api_key": "x"}, "must start with http"),
    ({"api_key": "chiave con spazi"}, "not an API key"),
    ({"api_key": "però"}, "not an API key"),
    ({"source": "jellystat"}, "Choose where"),
])
def test_what_can_not_be_saved(client, ready, data, why):
    resp = _save(client, **data)
    assert resp.status_code == 400 and why in _text(resp)
    cfg = runtime_config.viewings_config()
    assert (cfg["source"], cfg["url"], cfg["api_key"]) == ("tautulli", "http://seen.lan:8181", KEY)


def test_turning_it_off_forgets_the_key(client, db_session, ready):
    client.post("/settings/viewings", data={"source": "", "url": "http://seen.lan:8181"})
    assert settings_store.get_value(db_session, "viewings_api_key") is None
    assert not viewings.enabled()


def test_it_runs_at_five_unless_told_otherwise(db_session):
    assert runtime_config.job_run_hour("viewings") == 5


# ---- API ----

def test_api(client, db_session, server, ready):
    from app.services import api_keys

    settings_store.set_value(db_session, "api_enabled", "true")
    _row, token = api_keys.create(db_session, ready, "tests")
    auth = {"Authorization": f"Bearer {token}"}

    def get(path, **params):
        return client.get(f"/api/v1{path}", params=params, headers=auth).json()

    got = get("/appreciation")
    assert (got["source"], got["total"]["score"], got["total"]["watchers"]) == ("Tautulli", 82, 6)
    assert [x["title"] for x in got["libraries"]] == ["Film", "Serie"] and len(got["history"]) == 14
    idle = get("/users", idle_days=60)["items"]
    assert [(u["name"], u["last_viewed_at"] is None, u["viewings_known"]) for u in idle] == [
        ("Person 7", False, True), ("Person 8", True, True)]
    client.post("/settings/viewings", data={"source": ""})
    assert get("/appreciation") == {"source": None, "day": None, "total": None, "libraries": [], "history": []}
    assert get("/users", idle_days=60)["total"] == 0
    assert get(f"/users/{server[0].id}")["last_viewed_at"] is None

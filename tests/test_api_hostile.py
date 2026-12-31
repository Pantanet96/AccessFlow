"""The API against odd input: every route, every parameter. Whatever arrives,
the answer is JSON and never a 500."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from urllib.parse import quote

import pytest
from sqlalchemy import text
from sqlmodel import select

from app.auth import throttle
from app.db import engine
from app.models import ApiKey, Renewal, RenewalStatus, Subscription, from_local, utcnow
from app.services import api_keys
from tests.test_api import _get, _person, boss, key  # noqa: F401 - fixtures

ODD = ["", " ", "0", "-1", "99999999999999999999999999", "1.5", "nan", "null", "true", "à€😀", "%", "_",
       "' OR 1=1 --", "\x00", "../..", "2026-02-30", "0001-01-01", "9999-12-31", "2026-13", "2099-12",
       "x" * 5000, "<script>", "{{7*7}}"]


def _routes(client):
    api = next(r for r in client.app.routes if getattr(r, "name", "") == "api").app
    return api.openapi()["paths"]


def test_every_parameter_with_odd_values(client, db_session, key, boss, monkeypatch):  # noqa: F811
    monkeypatch.setattr(throttle, "API_MAX_HITS", 10**9)
    _person(db_session, "Ann", days=3)
    tried = 0
    for path, methods in _routes(client).items():
        if "get" not in methods:
            continue  # writes: tests/test_api_write.py
        for param in methods["get"].get("parameters", []):
            for value in ODD:
                if param["in"] == "path":
                    if value in ("", "../..") or "\x00" in value:
                        continue  # another address, not a value
                    resp = _get(client, key, path.replace("{user_id}", quote(value, safe="")))
                else:
                    resp = _get(client, key, path, **{param["name"]: value})
                tried += 1
                assert resp.status_code in (200, 404, 422), (path, param["name"], value, resp.text)
                assert resp.headers["content-type"] == "application/json"
    assert tried > 400


@pytest.mark.parametrize("header", [
    "", "Bearer", "Bearer ", "Basic YTpi", "Bearer a b c", "bearer af_ro_", "Bearer " + "x" * 8000,
    "Bearer af_rw_" + "%" * 43, b"Bearer \xff\xfe",
])
def test_odd_headers(client, key, header):  # noqa: F811
    resp = client.get("/api/v1/me", headers={"Authorization": header})
    assert resp.status_code == 401 and resp.json()["error"]["code"] in ("missing_key", "invalid_key")


def test_reading_changes_nothing(client, db_session, key, boss):  # noqa: F811
    _person(db_session, "Ann", days=-3, plex_email="ann@example.com")
    _get(client, key, "/me")  # the first use writes last_used_at

    def dump():
        with engine.connect() as c:
            tables = [t for (t,) in c.execute(text("SELECT name FROM sqlite_master WHERE type='table'"))]
            return {t: c.execute(text(f'SELECT * FROM "{t}"')).fetchall() for t in tables}

    before = dump()
    for path, methods in _routes(client).items():
        if path != "/libraries" and "get" in methods:  # Plex, not the database
            assert _get(client, key, path.replace("{user_id}", str(boss.id))).status_code == 200
    assert dump() == before


def test_many_requests_at_once(client, db_session, boss, key, monkeypatch):  # noqa: F811
    monkeypatch.setattr(throttle, "API_MAX_HITS", 60)
    for n in range(20):
        _person(db_session, f"P{n}", days=n)
    with ThreadPoolExecutor(12) as pool:
        codes = list(pool.map(lambda _n: _get(client, key, "/overview").status_code, range(80)))
    # The limit holds exactly also with requests in parallel.
    assert codes.count(200) == 60 and codes.count(429) == 20


def test_two_windows_making_the_same_key(client, db_session, boss, login_as):  # noqa: F811
    """The name is unique in the database too: a double click makes one key."""
    login_as(client, boss.id)
    data = {"name": "Twice", "days": "0", "current_password": "test-admin-pw"}
    with ThreadPoolExecutor(2) as pool:
        codes = sorted(pool.map(
            lambda _n: client.post("/settings/api/keys", data=data).status_code, range(2)))
    assert codes == [200, 400]
    assert len(db_session.exec(select(ApiKey)).all()) == 1


def test_a_name_taken_between_the_check_and_the_save(db_session, boss, monkeypatch):  # noqa: F811
    api_keys.create(db_session, boss, "Same")
    monkeypatch.setattr(api_keys, "list_all", lambda _s: [])
    with pytest.raises(api_keys.KeyNameError):
        api_keys.create(db_session, boss, "Same")


def test_names_are_shown_as_text(client, db_session, boss, login_as):  # noqa: F811
    login_as(client, boss.id)
    evil = "<img src=x>'\"</script>"
    resp = client.post("/settings/api/keys", data={
        "name": evil, "days": "0", "current_password": "test-admin-pw"})
    for page in (resp.text, client.get("/settings?group=api").text, client.get("/audit").text):
        assert "<img src=x>" not in page and "&lt;img src=x&gt;" in page


def test_days_follow_the_servers_clock(client, db_session, key, boss, monkeypatch):  # noqa: F811
    """A payment at 00:30 local belongs to that day, although in UTC it is the day before."""
    ann = _person(db_session, "Ann", days=30)
    sub = db_session.exec(select(Subscription).where(Subscription.user_id == ann.id)).one()
    db_session.add(Renewal(subscription_id=sub.id, plan_id=sub.plan_id, amount_cents=500,
                           status=RenewalStatus.paid, paid_at=from_local(datetime(2026, 7, 1, 0, 30))))
    db_session.commit()
    july = {"from": "2026-07-01", "to": "2026-07-01"}
    assert _get(client, key, "/payments", **july).json()["items"][0]["paid_on"] == "2026-07-01"
    assert _get(client, key, "/payments", **{"to": "2026-06-30"}).json()["total"] == 0
    assert _get(client, key, "/reports/summary", month="2026-07").json()["collected_cents"] == 500
    assert _get(client, key, "/reports/summary", month="2026-06").json()["collected_cents"] == 0


def test_a_key_that_ends_right_now(db_session, boss):  # noqa: F811
    row, token = api_keys.create(db_session, boss, "k", days=30)
    row.expires_at = utcnow() + timedelta(seconds=30)
    db_session.commit()
    assert api_keys.find(db_session, token) is not None
    row.expires_at = utcnow()
    db_session.commit()
    assert api_keys.find(db_session, token) is None


def test_password_change_and_guesses(client, db_session, boss, login_as):  # noqa: F811
    login_as(client, boss.id)
    data = {"name": "k", "days": "0", "current_password": "nope"}
    codes = [client.post("/settings/api/keys", data=data).status_code for _ in range(throttle.MAX_FAILS + 1)]
    assert codes[-1] == 429
    good = client.post("/settings/api/keys", data={**data, "current_password": "test-admin-pw"})
    assert good.status_code == 429 and db_session.exec(select(ApiKey)).all() == []

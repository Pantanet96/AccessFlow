"""The REST API: who gets in, what comes out, what stays in."""
import json
from datetime import timedelta

import pytest
from sqlmodel import Session, select

from app import maintenance, runtime_config
from app.auth import throttle
from app.db import engine
from app.models import (
    ApiKey, AppUser, AuditLog, Invite, Label, Plan, PushDevice, Renewal, RenewalStatus, Role,
    Subscription, UserLabel, UserNote, local_date, local_noon, utcnow,
)
from app.services import api_keys, plex_service, push, settings_store

API = "/api/v1"


@pytest.fixture
def boss(db_session):
    return db_session.exec(select(AppUser).where(AppUser.role == Role.superadmin)).one()


@pytest.fixture
def key(client, db_session, boss):
    """The API on, a key, and no cookie or browser header anywhere."""
    settings_store.set_value(db_session, "api_enabled", "true")
    _row, token = api_keys.create(db_session, boss, "tests")
    client.headers.pop("Origin")
    return token


def _get(client, key, path, **params):
    return client.get(API + path, params=params, headers={"Authorization": f"Bearer {key}"})


def _error(resp):
    assert set(resp.json()) == {"error"} and resp.json()["error"]["message"]
    return resp.status_code, resp.json()["error"]["code"]


def _person(session, name, *, days=None, plan="bronze", **fields):
    user = AppUser(role=fields.pop("role", Role.user), real_name=name, **fields)
    session.add(user)
    session.commit()
    if days is not None:
        plan_id = session.exec(select(Plan.id).where(Plan.slug == plan)).one()
        session.add(Subscription(
            user_id=user.id, plan_id=plan_id,
            expiry_at=local_noon(local_date(utcnow()) + timedelta(days=days))))
        session.commit()
    session.refresh(user)
    return user


# ---- Getting in ----

def test_off_by_default_and_off_beats_a_good_key(client, db_session, boss):
    _row, token = api_keys.create(db_session, boss, "early")
    assert _error(_get(client, token, "/me")) == (403, "api_disabled")


def test_the_key_goes_in_either_header(client, key):
    assert _get(client, key, "/me").json()["key"] == "tests"
    assert client.get(f"{API}/me", headers={"X-API-Key": key}).status_code == 200
    assert _error(client.get(f"{API}/me")) == (401, "missing_key")
    assert _error(client.get(f"{API}/me", params={"api_key": key})) == (401, "missing_key")


def test_the_session_cookie_opens_nothing(client, key, boss, login_as):
    login_as(client, boss.id)
    assert client.get("/users").status_code == 200  # the site does
    for method in ("get", "post", "delete"):
        assert getattr(client, method)(f"{API}/users").status_code in (401, 405)
    assert _error(client.get(f"{API}/users")) == (401, "missing_key")


def test_every_route_wants_a_key(client, key):
    paths = [r.path for r in client.app.routes if getattr(r, "name", "") == "api"]
    api = next(r for r in client.app.routes if getattr(r, "name", "") == "api").app
    assert paths == [API]
    spec = api.openapi()["paths"]
    assert len(spec) >= 14
    for path in [*(p for p, ways in spec.items() if "get" in ways), "/openapi.json"]:
        resp = client.get(API + path.replace("{user_id}", "1"))
        assert _error(resp) == (401, "missing_key"), path


@pytest.mark.parametrize("break_it", ["wrong", "revoked", "expired", "demoted", "removed"])
def test_keys_that_do_not_open(client, db_session, boss, key, break_it):
    row = db_session.exec(select(ApiKey)).one()
    if break_it == "wrong":
        key = key[:-1] + ("A" if key[-1] != "A" else "B")
    elif break_it == "revoked":
        api_keys.revoke(db_session, boss, row)
    elif break_it == "expired":
        row.expires_at = utcnow() - timedelta(seconds=1)
    elif break_it == "demoted":
        boss.role = Role.admin
    else:
        boss.is_active = False
    db_session.commit()
    try:
        assert _error(_get(client, key, "/me")) == (401, "invalid_key")
    finally:  # seed_all wants its superadmin back
        boss.role, boss.is_active = Role.superadmin, True
        db_session.commit()


def test_wrong_keys_lock_but_never_the_good_one(client, db_session, key):
    codes = [_get(client, "af_ro_" + "x" * 43, "/me").status_code for _ in range(throttle.MAX_FAILS + 3)]
    assert codes == [401] * (throttle.MAX_FAILS - 1) + [429] * 4
    resp = _get(client, "nonsense", "/me")
    assert _error(resp) == (429, "too_many_attempts") and int(resp.headers["Retry-After"]) > 0
    assert _get(client, key, "/me").status_code == 200
    assert throttle.ip_locked("testclient") is None  # the sign-in page is not touched
    # One line in the log, not one per attempt.
    assert len(db_session.exec(select(AuditLog).where(AuditLog.action == "api_lockout")).all()) == 1


def test_too_many_requests_with_one_key(client, db_session, boss, key, monkeypatch):
    monkeypatch.setattr(throttle, "API_MAX_HITS", 3)
    assert [_get(client, key, "/me").status_code for _ in range(4)] == [200, 200, 200, 429]
    assert _error(_get(client, key, "/me")) == (429, "rate_limited")
    _row, other = api_keys.create(db_session, boss, "other")
    assert _get(client, other, "/me").status_code == 200


def test_only_the_hash_is_stored_and_the_use_is_noted(client, db_session, key):
    row = db_session.exec(select(ApiKey)).one()
    assert key not in row.model_dump_json() and row.last_used_at is None
    _get(client, key, "/me")
    db_session.refresh(row)
    first = row.last_used_at
    assert first is not None and row.last_used_ip == "testclient"
    _get(client, key, "/me")
    db_session.refresh(row)
    assert row.last_used_at == first  # once a minute is enough


def test_answers_are_json_even_when_something_is_wrong(client, key, monkeypatch):
    assert _error(_get(client, key, "/nothing")) == (404, "not_found")
    assert _error(_get(client, key, "/users/999999")) == (404, "not_found")
    assert _error(_get(client, key, "/users/99999999999999999999999")) == (422, "invalid_request")
    assert _error(client.post(f"{API}/users", headers={"X-API-Key": key})) == (405, "method_not_allowed")
    assert _error(_get(client, key, "/users", limit=0)) == (422, "invalid_request")
    assert _error(_get(client, key, "/reports/summary", month="2026-13")) == (422, "invalid_request")
    assert _error(_get(client, key, "/payments", **{"from": "yesterday"})) == (422, "invalid_request")
    monkeypatch.setattr(maintenance, "_closed", True)
    resp = _get(client, key, "/me")
    assert _error(resp) == (503, "maintenance") and resp.headers["Retry-After"]


def test_nothing_is_cached_and_the_site_no_longer_describes_itself(client, key):
    assert _get(client, key, "/me").headers["Cache-Control"] == "no-store"
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert client.get(path).status_code == 404
    spec = _get(client, key, "/openapi.json").json()
    assert spec["servers"] == [{"url": API}] and "/users" in spec["paths"]


# ---- What comes out ----

def test_users_with_filters_and_pages(client, db_session, key, boss):
    mod = _person(db_session, "Mod", role=Role.moderator)
    ann = _person(db_session, "Ann", days=3, manager_id=mod.id, plex_email="ann@example.com")
    _person(db_session, "Bob", days=40)
    _person(db_session, "Cid", days=-2)
    _person(db_session, "Dan", days=20, access_suspended=True)
    _person(db_session, "Eve")
    label = Label(name="Gym")
    db_session.add(label)
    db_session.commit()
    db_session.add(UserLabel(user_id=ann.id, label_id=label.id))
    db_session.commit()

    def names(**params):
        body = _get(client, key, "/users", **params).json()
        assert body["total"] >= len(body["items"])
        return [u["name"] for u in body["items"]]

    assert names(role="user") == ["Ann", "Bob", "Cid", "Dan", "Eve"]
    assert names(role="user", limit=2, offset=1) == ["Bob", "Cid"]
    assert names(state="soon") == ["Ann"]
    assert names(state=["expired", "suspended"]) == ["Cid", "Dan"]
    assert names(state="none") == ["Eve"]
    assert names(label="gym") == ["Ann"]
    assert names(q="EXAMPLE") == ["Ann"]
    assert names(manager_id=mod.id) == ["Ann"]
    assert "Ann" not in names(manager_id=0) and "Bob" in names(manager_id=0)
    assert names(expires_within=30) == ["Ann", "Dan"]
    assert _error(_get(client, key, "/users", state="sooon")) == (422, "invalid_request")

    row = _get(client, key, "/users", q="ann").json()["items"][0]
    assert row["manager"] == {"id": mod.id, "name": "Mod"} and row["labels"] == ["Gym"]
    assert row["plan"]["name"] == "Bronze" and row["days_left"] == 3
    assert row["expires_on"] == (local_date(utcnow()) + timedelta(days=3)).isoformat()
    assert "expires_at" not in row and row["created_at"].endswith("Z")


def test_one_person_in_detail(client, db_session, key, boss):
    ann = _person(db_session, "Ann", days=3, shared_libraries='["Films"]')
    sub = db_session.exec(select(Subscription).where(Subscription.user_id == ann.id)).one()
    db_session.add(UserNote(user_id=ann.id, author_id=boss.id, text="Pays in cash"))
    db_session.add(Renewal(subscription_id=sub.id, plan_id=sub.plan_id, amount_cents=500))
    db_session.commit()
    body = _get(client, key, f"/users/{ann.id}").json()
    assert body["libraries"] == ["Films"] and body["all_libraries"] is False
    assert body["notes"][0]["text"] == "Pays in cash" and body["notes"][0]["author"] == boss.real_name
    assert body["renewals"][0]["status"] == "pending" and body["subscription_id"] == sub.id
    eve = _person(db_session, "Eve")
    body = _get(client, key, f"/users/{eve.id}").json()
    assert body["plan"] is None and body["renewals"] == [] and body["all_libraries"] is True


def test_todo_lists_and_the_overview_agree(client, db_session, key):
    _person(db_session, "Late", days=-2)
    _person(db_session, "Later", days=5)
    _person(db_session, "Far", days=60)
    gone = _person(db_session, "Gone", days=-40, plex_email="gone@example.com")
    waiting = _person(db_session, "Waiting", days=2)
    sub = db_session.exec(select(Subscription).where(Subscription.user_id == waiting.id)).one()
    db_session.add(Renewal(subscription_id=sub.id, plan_id=sub.plan_id, amount_cents=500))
    db_session.commit()

    collect = _get(client, key, "/collect", days=7).json()
    assert [r["name"] for r in collect["items"]] == ["Late", "Later"]
    assert collect["total_cents"] == 1000 and collect["currency"] == "EUR"
    page = _get(client, key, "/collect", days=7, limit=1).json()
    assert (len(page["items"]), page["total"], page["total_cents"]) == (1, 2, 1000)
    pending = _get(client, key, "/renewals/pending").json()
    assert [r["name"] for r in pending["items"]] == ["Waiting"]
    removals = _get(client, key, "/removals").json()["items"]
    assert [(r["user_id"], r["days_over"]) for r in removals] == [(gone.id, 40)]

    now = _get(client, key, "/overview").json()
    assert (now["to_collect"], now["to_collect_cents"]) == (2, 1000)
    assert (now["pending_renewals"], now["pending_renewals_cents"]) == (1, 500)
    assert now["to_remove"] == 1 and now["people"]["soon"] == 2


def test_money(client, db_session, key, boss):
    ann = _person(db_session, "Ann", days=30)
    sub = db_session.exec(select(Subscription).where(Subscription.user_id == ann.id)).one()
    today = local_date(utcnow())
    for days, cents in ((0, 500), (400, 700)):
        db_session.add(Renewal(
            subscription_id=sub.id, plan_id=sub.plan_id, amount_cents=cents, causale="cash",
            status=RenewalStatus.paid, collected_by=boss.id,
            paid_at=local_noon(today - timedelta(days=days))))
    db_session.commit()
    everything = _get(client, key, "/payments").json()
    assert (everything["total"], everything["total_cents"]) == (2, 1200)
    one = _get(client, key, "/payments", **{"from": today.isoformat(), "to": today.isoformat()}).json()
    assert [p["amount_cents"] for p in one["items"]] == [500]
    assert one["items"][0]["paid_on"] == today.isoformat() and one["items"][0]["collected_by"] == boss.real_name
    month = _get(client, key, "/reports/summary").json()
    assert month["collected_cents"] == 500 and month["month"] == today.strftime("%Y-%m")
    assert month["managers"][0]["manager"] is None
    series = _get(client, key, "/reports/monthly", months=2).json()["items"]
    assert [m["collected_cents"] for m in series] == [0, 500]


def test_activity_log_page_by_page(client, db_session, key, boss):
    first = _get(client, key, "/audit", limit=1).json()
    assert first["items"][0]["action"] == "create_api_key"
    assert first["items"][0]["detail"]["name"] == "tests" and first["next_before_id"] is None
    ann = _person(db_session, "Ann")
    for n in range(3):
        db_session.add(AuditLog(actor_id=None if n == 0 else boss.id, action="suspend_access",
                                target_type="app_user", target_id=str(ann.id)))
    db_session.commit()
    page = _get(client, key, "/audit", user_id=ann.id, limit=2).json()
    rest = _get(client, key, "/audit", user_id=ann.id, limit=2, before_id=page["next_before_id"]).json()
    assert len(page["items"]) == 2 and page["items"][0]["target"] == "Ann"
    assert [e["actor"] for e in rest["items"]] == [None] and rest["next_before_id"] is None


def test_catalogue_invites_and_jobs(client, db_session, key, boss, monkeypatch):
    plans = {p["name"]: p for p in _get(client, key, "/plans").json()["items"]}
    assert plans["Bronze"]["kind"] == "paid" and plans["Bronze"]["price_cents"] == 500
    db_session.add(Invite(email="new@example.com", real_name="New", token="secret-link",
                          created_by=boss.id, manager_id=boss.id))
    db_session.commit()
    resp = _get(client, key, "/invites")
    assert resp.json()["items"][0]["email"] == "new@example.com" and "secret-link" not in resp.text
    assert {"id", "next_run_at", "last_run"} == set(_get(client, key, "/jobs").json()["items"][0])
    monkeypatch.setattr(plex_service, "list_sections", lambda: [{"key": "1", "title": "Films"}])
    assert _get(client, key, "/libraries").json() == {"items": [{"title": "Films"}]}

    def down():
        raise plex_service.PlexNotConnected("no")
    monkeypatch.setattr(plex_service, "list_sections", down)
    assert _error(_get(client, key, "/libraries")) == (503, "plex_unavailable")


def test_secrets_never_come_out(client, db_session, key, boss):
    boss.telegram_id = "555000111"
    db_session.commit()
    for path in ("/me", "/users", f"/users/{boss.id}", "/audit", "/overview", "/openapi.json"):
        text = _get(client, key, path).text
        assert boss.password_hash not in text and key not in text and "555000111" not in text
    spec = json.dumps(_get(client, key, "/openapi.json").json()["components"])
    for word in ("password", "token", "hash", "session_gen"):
        assert word not in spec


# ---- Settings > API ----

def _create(client, **data):
    return client.post("/settings/api/keys", data={
        "name": "Home Assistant", "days": "0", "current_password": "test-admin-pw", **data})


def test_make_and_revoke_a_key_from_the_settings(client, db_session, boss, login_as):
    login_as(client, boss.id)
    client.post("/settings/api", data={"api_enabled": "on"})
    assert runtime_config.api_enabled() is True
    resp = _create(client, days="30")
    assert resp.status_code == 200 and resp.headers["Cache-Control"] == "no-store"
    token = resp.text.split('readonly value="')[1].split('"')[0]
    assert _get(client, token, "/me").json()["key"] == "Home Assistant"
    page = client.get("/settings?group=api").text
    assert "Home Assistant" in page and token not in page  # shown once

    row = db_session.exec(select(ApiKey)).one()
    assert timedelta(days=29) < row.expires_at - utcnow() <= timedelta(days=30)
    client.post(f"/settings/api/keys/{row.id}/revoke")
    assert client.post(f"/settings/api/keys/{row.id}/revoke", follow_redirects=False).status_code == 303
    assert _error(_get(client, token, "/me")) == (401, "invalid_key")
    actions = [a.action for a in db_session.exec(select(AuditLog).order_by(AuditLog.id)).all()]
    assert actions == ["settings_api", "create_api_key", "revoke_api_key"]


@pytest.mark.parametrize("data", [
    {"name": "  "}, {"name": "home  ASSISTANT"}, {"days": "7"}, {"days": "x"},
    {"current_password": "wrong"},
])
def test_a_key_that_is_not_made(client, db_session, boss, login_as, data):
    login_as(client, boss.id)
    api_keys.create(db_session, boss, "Home Assistant")
    resp = _create(client, **{"name": "Other", **data})
    assert resp.status_code == 400 and "readonly" not in resp.text
    assert len(db_session.exec(select(ApiKey)).all()) == 1


def test_only_the_superadmin_handles_keys(client, db_session, login_as):
    admin = _person(db_session, "Admin", role=Role.admin)
    login_as(client, admin.id)
    assert client.get("/settings?group=api").status_code == 403
    assert client.post("/settings/api", data={"api_enabled": "on"}).status_code == 403
    assert _create(client).status_code == 403
    assert client.post("/settings/api/keys/1/revoke").status_code == 403


def test_a_restore_does_not_bring_back_revoked_keys(client, db_session, boss):
    from app.services import backup, restore

    settings_store.set_value(db_session, "api_enabled", "true")
    kept, _token = api_keys.create(db_session, boss, "kept")
    gone, _token = api_keys.create(db_session, boss, "gone")
    name = backup.backup_database().name
    boss_id = boss.id
    api_keys.revoke(db_session, boss, gone)
    settings_store.set_value(db_session, "api_enabled", "false")
    db_session.expunge_all()
    db_session.close()
    restore.restore(restore.source_path(name), actor_id=boss_id, label=name)
    with Session(engine) as session:
        assert [k.name for k in session.exec(select(ApiKey)).all()] == ["kept"]
    assert runtime_config.api_enabled() is False


def test_which_messages_reach_a_person(client, db_session, key):
    """An assistant could only guess whether the receipt had arrived."""
    person = _person(db_session, "Ann", plex_email="ann@example.com", notify_via_email=True, telegram_id="555",
                     notify_via_telegram=True)

    def ways():
        return _get(client, key, f"/users/{person.id}").json()["reachable_by"]

    assert ways() == []  # nothing is set up on the server
    settings_store.set_value(db_session, "smtp_host", "mail.example.com")
    settings_store.set_value(db_session, "telegram_bot_token", "1:x")
    assert ways() == ["email", "telegram"]
    db_session.add(PushDevice(user_id=person.id, endpoint="https://x", p256dh="", auth="",
                              key_id=push._key_id(push.public_key(db_session))))
    person.notify_via_email = False
    db_session.add(person)
    db_session.commit()
    assert ways() == ["telegram", "push"]

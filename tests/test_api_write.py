"""Writing through the API: who may, what happens, and what happens only once."""
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from types import SimpleNamespace

import pytest
from sqlmodel import Session, func, select

from app.api import errors, once
from app.auth import throttle
from app.db import engine
from app.models import (
    ApiKey, ApiRequest, AppUser, AuditLog, Broadcast, Invite, Label, Plan, Renewal, RenewalStatus,
    Role, Subscription, UserNote, local_date, utcnow,
)
from app.services import api_keys, notifications, plex_service, settings_store
from tests.test_api import API, _error, _get, _person, boss  # noqa: F401 - fixtures


@pytest.fixture
def keys(client, db_session, boss):  # noqa: F811
    settings_store.set_value(db_session, "api_enabled", "true")
    client.headers.pop("Origin")
    return {a: api_keys.create(db_session, boss, f"key {a}", access=a)[1] for a in api_keys.ACCESS}


@pytest.fixture
def plex(monkeypatch):
    """A Plex that says yes and remembers. plex.down = True: it doesn't respond."""
    fake = SimpleNamespace(calls=[], down=False)

    def call(name, answer=None):
        def run(*args, **kwargs):
            if fake.down:
                raise RuntimeError("no Plex")
            fake.calls.append((name, *args))
            return answer
        monkeypatch.setattr(plex_service, name, run)

    for name in ("share", "unshare", "remove_friend", "invite_friend", "cancel_invite"):
        call(name)
    call("list_sections", [{"title": t} for t in ("Movies", "Series", "Kids")])
    return fake


@pytest.fixture
def told(monkeypatch):
    """The messages people would get."""
    sent = []
    monkeypatch.setattr(notifications, "send_renewal_notice",
                        lambda renewal_id, paid=False: sent.append(("renewal", renewal_id, paid)))
    monkeypatch.setattr(notifications, "send_library_given",
                        lambda user_id, titles, until: sent.append(("libraries", user_id, titles)))
    monkeypatch.setattr(notifications, "notify_invite",
                        lambda _s, row, resend=False: sent.append(("invite", row.email, resend)) or True)
    monkeypatch.setattr(notifications, "notify_expiry_manual",
                        lambda _s, sub: sent.append(("reminder", sub.user_id)) or 1)
    return sent


def _send(client, key, method, path, body=None, idem=None, **headers):
    headers["Authorization"] = f"Bearer {key}"
    if idem is not None:
        headers["Idempotency-Key"] = idem
    return client.request(method, API + path, json=body, headers=headers)


def _expiry(session, person):
    session.expire_all()
    return local_date(session.exec(
        select(Subscription.expiry_at).where(Subscription.user_id == person.id)
        .order_by(Subscription.id.desc())).first())


def _today():
    return local_date(utcnow())


def _operations(client):
    api = next(r for r in client.app.routes if getattr(r, "name", "") == "api").app
    return [(path, method, op) for path, methods in api.openapi()["paths"].items()
            for method, op in methods.items()]


# ---- Who may ----

def test_a_read_key_writes_nothing_and_a_write_key_not_everything(client, db_session, keys, boss, plex):  # noqa: F811
    ann = _person(db_session, "Ann", days=3)
    ways = [(p, m, op) for p, m, op in _operations(client) if m != "get"]
    assert len(ways) >= 24
    before = db_session.exec(select(func.count(AuditLog.id))).one()
    for path, method, op in ways:
        path = path.replace("{user_id}", str(ann.id))
        for part in ("renewal_id", "note_id", "temporary_id", "invite_id"):
            path = path.replace("{%s}" % part, "1")
        assert _error(_send(client, "", method, path, {})) == (401, "missing_key"), path
        assert _error(_send(client, keys["ro"], method, path, {})) == (403, "read_only_key"), path
        if op["tags"] == ["can't be undone"]:
            assert _error(_send(client, keys["rw"], method, path, {})) == (403, "not_allowed"), path
    assert db_session.exec(select(func.count(AuditLog.id))).one() == before and plex.calls == []
    assert _get(client, keys["danger"], "/me").json()["allow_danger"] is True


def test_the_superadmin_and_who_is_gone_are_left_alone(client, db_session, keys, boss, plex):  # noqa: F811
    gone = _person(db_session, "Gone", days=3, is_active=False)
    for method, what in (("POST", "/suspend"), ("POST", "/remove-from-plex"), ("DELETE", "?remove_from_plex=true")):
        assert _error(_send(client, keys["danger"], method, f"/users/{boss.id}{what}")) == (403, "not_allowed")
        assert _error(_send(client, keys["danger"], method, f"/users/{gone.id}{what}")) == (409, "not_possible")
        assert _error(_send(client, keys["danger"], method, f"/users/99999{what}")) == (404, "not_found")
    assert plex.calls == []


def test_a_field_that_does_not_exist_is_refused(client, db_session, keys):
    ann = _person(db_session, "Ann", days=3)
    resp = _send(client, keys["rw"], "PUT", f"/users/{ann.id}/expiry",
                 {"expires_on": "2027-01-01", "expiry": "2028-01-01"})
    assert _error(resp) == (422, "invalid_request")
    assert _expiry(db_session, ann) == _today() + timedelta(days=3)


@pytest.mark.parametrize("headers", [{"Content-Length": "999999999"}, {"Transfer-Encoding": "chunked"}])
def test_a_huge_body_is_refused_before_reading_it(client, headers):
    resp = client.post(f"{API}/broadcast", content=b"{}", headers=headers)
    assert _error(resp) == (413, "too_large")
    assert _error(client.post(f"{API}/broadcast", content=b"x" * (errors.MAX_BODY + 1))) == (413, "too_large")


# ---- Payments ----

def test_a_payment_extends_once_however_often_it_is_sent(client, db_session, keys, plex, told):
    ann = _person(db_session, "Ann", days=10, plex_email="ann@example.com")
    body = {"reference": "PayPal 1AB", "amount_cents": 500}
    path = f"/users/{ann.id}/payments"
    assert _error(_send(client, keys["rw"], "POST", path, body)) == (422, "idempotency_key_required")

    first = _send(client, keys["rw"], "POST", path, body, idem="1AB")
    assert first.status_code == 200, first.text
    assert first.json()["amount_cents"] == 500 and first.json()["access_restored"] is True
    end = _expiry(db_session, ann)
    assert end > _today() + timedelta(days=35)
    assert first.json()["user"]["expires_on"] == end.isoformat()

    for key in ("rw", "danger"):  # another key of the same owner is still the same payment
        again = _send(client, keys[key], "POST", path, body, idem="1AB")
        assert again.json() == first.json() and again.headers["Idempotent-Replay"] == "true"
    other = _send(client, keys["rw"], "POST", path, {**body, "periods": 2}, idem="1AB")
    assert _error(other) == (422, "idempotency_key_reused")
    assert _expiry(db_session, ann) == end
    paid = db_session.exec(select(Renewal)).all()
    assert [(r.causale, r.status) for r in paid] == [("PayPal 1AB", RenewalStatus.paid)]
    assert told == [("renewal", paid[0].id, True)]


def test_payments_at_the_same_moment(client, db_session, keys, plex, told):
    ann = _person(db_session, "Ann", days=10)
    body, path = {"reference": "cash"}, f"/users/{ann.id}/payments"

    def pay(n):
        return _send(client, keys["rw"], "POST", path, body, idem="same").status_code

    with ThreadPoolExecutor(8) as pool:
        codes = list(pool.map(pay, range(8)))
    assert set(codes) <= {200, 409} and 200 in codes
    assert db_session.exec(select(func.count(Renewal.id))).one() == 1
    assert pay(0) == 200 and db_session.exec(select(func.count(Renewal.id))).one() == 1


def test_a_payment_that_does_not_match_records_nothing(client, db_session, keys, plex, told):
    ann, end = _person(db_session, "Ann", days=10), _today() + timedelta(days=10)
    path = f"/users/{ann.id}/payments"

    def pay(expected, **body):
        assert _error(_send(client, keys["rw"], "POST", path, {"reference": "x", **body}, idem="k")) == expected

    pay((409, "amount_mismatch"), amount_cents=499)
    pay((409, "amount_mismatch"), amount_cents=500, periods=2)
    pay((422, "invalid_request"), paid_on=(_today() + timedelta(days=1)).isoformat())
    pay((422, "invalid_request"), reference="   ")
    pay((422, "invalid_request"), periods=61)
    assert db_session.exec(select(Renewal)).all() == [] and _expiry(db_session, ann) == end
    # Nothing was done, so the same Idempotency-Key is good for the corrected request.
    assert db_session.exec(select(ApiRequest)).all() == []
    ok = _send(client, keys["rw"], "POST", path, {"reference": "x", "amount_cents": 1000, "periods": 2}, idem="k")
    assert ok.status_code == 200 and ok.json()["periods"] == 2

    for person, code in ((_person(db_session, "None"), "no_subscription"),
                         (_person(db_session, "Free", days=5, plan="family_friends"), "not_possible"),
                         (_person(db_session, "Trial", days=5, plan="trial"), "not_possible")):
        resp = _send(client, keys["rw"], "POST", f"/users/{person.id}/payments", {"reference": "x"}, idem="f")
        assert _error(resp) == (409, code), person.real_name


def test_a_renewal_opened_then_paid_or_deleted(client, db_session, keys, plex, told):
    ann = _person(db_session, "Ann", days=10)
    renewals = f"/users/{ann.id}/renewals"
    opened = _send(client, keys["rw"], "POST", renewals, {"periods": 3}).json()["renewals"]
    assert [(r["status"], r["amount_cents"]) for r in opened] == [("pending", 1500)]
    assert _error(_send(client, keys["rw"], "POST", renewals)) == (409, "renewal_pending")
    # A payment for a different duration is not guessed at.
    other = _send(client, keys["rw"], "POST", f"/users/{ann.id}/payments", {"reference": "x", "periods": 1}, idem="a")
    assert _error(other) == (409, "renewal_pending")

    one = f"/renewals/{opened[0]['id']}"
    assert _error(_send(client, keys["rw"], "POST", f"{one}/pay", {"reference": "x", "amount_cents": 1})) \
        == (409, "amount_mismatch")
    yesterday = _today() - timedelta(days=1)
    paid = _send(client, keys["rw"], "POST", f"{one}/pay", {"reference": "Bank", "paid_on": yesterday.isoformat()})
    assert paid.status_code == 200 and paid.json()["periods"] == 3
    assert _get(client, keys["rw"], "/payments").json()["items"][0]["paid_on"] == yesterday.isoformat()
    for method, path in (("POST", f"{one}/pay"), ("DELETE", one)):
        assert _error(_send(client, keys["rw"], method, path, {"reference": "x"} if method == "POST" else None)) \
            == (409, "already_paid")

    new = _send(client, keys["rw"], "POST", renewals).json()["renewals"]
    pending = next(r["id"] for r in new if r["status"] == "pending")
    left = _send(client, keys["rw"], "DELETE", f"/renewals/{pending}").json()["renewals"]
    assert [r["status"] for r in left] == ["paid"]
    assert _error(_send(client, keys["rw"], "DELETE", f"/renewals/{pending}")) == (404, "not_found")


def test_a_payment_while_plex_is_down_is_recorded(client, db_session, keys, plex, told):
    ann = _person(db_session, "Ann", days=-20, plex_email="ann@example.com", access_suspended=True)
    plex.down = True
    done = _send(client, keys["rw"], "POST", f"/users/{ann.id}/payments", {"reference": "x"}, idem="k").json()
    assert done["access_restored"] is False and done["user"]["access_suspended"] is True
    plex.down = False
    back = _send(client, keys["rw"], "POST", f"/users/{ann.id}/reactivate").json()
    assert back["access_suspended"] is False
    assert db_session.exec(select(func.count(Renewal.id))).one() == 1


# ---- Interrupted, busy, old ----

def test_a_request_cut_halfway_is_not_done_again(client, db_session, keys, plex, told, monkeypatch):
    ann = _person(db_session, "Ann", days=10)
    monkeypatch.setattr("app.api.write.user_detail", lambda *_a: 1 / 0)  # after the payment
    path, body = f"/users/{ann.id}/payments", {"reference": "x"}
    with pytest.raises(ZeroDivisionError):
        _send(client, keys["rw"], "POST", path, body, idem="k")
    monkeypatch.undo()
    assert _error(_send(client, keys["rw"], "POST", path, body, idem="k")) == (409, "outcome_unknown")
    db_session.expire_all()
    assert db_session.exec(select(func.count(Renewal.id))).one() == 1
    assert once._running == set()


def test_two_changes_to_the_same_person(client, db_session, keys, plex, monkeypatch):
    ann = _person(db_session, "Ann", days=10, plex_email="ann@example.com")
    bob = _person(db_session, "Bob", days=10)
    inside, go = threading.Event(), threading.Event()

    def slow(*_a):
        inside.set()
        assert go.wait(10)

    monkeypatch.setattr(plex_service, "unshare", slow)
    with ThreadPoolExecutor(1) as pool:
        first = pool.submit(_send, client, keys["rw"], "POST", f"/users/{ann.id}/suspend")
        assert inside.wait(10)
        busy = _send(client, keys["rw"], "POST", f"/users/{ann.id}/reactivate")
        assert _error(busy) == (409, "busy") and busy.headers["Retry-After"] == "2"
        assert _send(client, keys["rw"], "POST", f"/users/{bob.id}/notes", {"text": "x"}).status_code == 200
        go.set()
        assert first.result().json()["access_suspended"] is True


def test_old_requests_are_forgotten(client, db_session, keys):
    ann = _person(db_session, "Ann")
    db_session.add(ApiRequest(idempotency_key="old", fingerprint="x", status=200, response="{}",
                              created_at=utcnow() - once.KEEP - timedelta(minutes=1)))
    db_session.commit()
    _send(client, keys["rw"], "POST", f"/users/{ann.id}/notes", {"text": "x"}, idem="new")
    db_session.expire_all()
    assert db_session.exec(select(ApiRequest.idempotency_key)).all() == ["new"]


# ---- Subscription ----

def test_plans(client, db_session, keys, plex):
    plans = {p.slug: p.id for p in db_session.exec(select(Plan)).all()}
    ann = _person(db_session, "Ann")
    path = f"/users/{ann.id}/plan"

    def put(**body):
        return _send(client, keys["rw"], "PUT", path, body)

    assert _error(put(plan_id=9999)) == (422, "invalid_request")
    assert _error(put(plan_id=plans["bronze"], trial_days=3)) == (422, "invalid_request")
    assert _error(put(plan_id=plans["trial"], periods=2)) == (422, "invalid_request")
    assert db_session.exec(select(Subscription)).all() == []

    trial = put(plan_id=plans["trial"], trial_days=5).json()
    assert trial["expires_on"] == (_today() + timedelta(days=5)).isoformat()
    more = _send(client, keys["rw"], "POST", f"/users/{ann.id}/trial/extend", {"days": 2}).json()
    assert more["expires_on"] == (_today() + timedelta(days=7)).isoformat()

    assert _error(put(plan_id=plans["bronze"], periods=2)) == (422, "invalid_request")  # since when?
    future = (_today() + timedelta(days=1)).isoformat()
    assert _error(put(plan_id=plans["bronze"], paid_from=future)) == (422, "invalid_request")
    paid = put(plan_id=plans["bronze"], paid_from=_today().isoformat(), periods=2).json()
    assert [(r["status"], r["amount_cents"]) for r in paid["renewals"]] == [("paid", 1000)]
    assert _error(_send(client, keys["rw"], "POST", f"/users/{ann.id}/trial/extend", {"days": 2})) \
        == (409, "not_possible")
    assert _error(put(plan_id=plans["gold"], paid_from=_today().isoformat())) == (422, "invalid_request")
    gold = put(plan_id=plans["gold"]).json()
    assert gold["plan"]["name"] == "Gold" and gold["expires_on"] == paid["expires_on"]


def test_expiry_and_wont_renew(client, db_session, keys, plex):
    ann = _person(db_session, "Ann", days=-3)
    base = f"/users/{ann.id}"
    day = (_today() + timedelta(days=9)).isoformat()
    assert _send(client, keys["rw"], "PUT", f"{base}/expiry", {"expires_on": day}).json()["expires_on"] == day
    off = _send(client, keys["rw"], "PUT", f"{base}/wont-renew", {"wont_renew": True}).json()
    assert off["wont_renew"] is True
    assert db_session.exec(select(Renewal)).all() == []
    free = _person(db_session, "Free")
    assert _error(_send(client, keys["rw"], "PUT", f"/users/{free.id}/expiry", {"expires_on": day})) \
        == (409, "no_subscription")
    assert _error(_send(client, keys["rw"], "PUT", f"{base}/expiry", {"expires_on": "1970-01-01"})) \
        == (422, "invalid_request")


def test_reminder(client, db_session, keys, told):
    ann = _person(db_session, "Ann", days=3)
    assert _send(client, keys["rw"], "POST", f"/users/{ann.id}/reminder").json() == {"sent": 1}
    assert told == [("reminder", ann.id)]


# ---- Access ----

def test_suspend_and_reactivate(client, db_session, keys, plex):
    ann = _person(db_session, "Ann", days=3, plex_email="ann@example.com")
    base = f"/users/{ann.id}"
    plex.down = True
    assert _error(_send(client, keys["rw"], "POST", f"{base}/suspend")) == (502, "plex_unavailable")
    assert _get(client, keys["rw"], base).json()["access_suspended"] is False
    plex.down = False
    assert _send(client, keys["rw"], "POST", f"{base}/suspend").json()["access_suspended"] is True
    assert _send(client, keys["rw"], "POST", f"{base}/reactivate").json()["access_suspended"] is False
    assert [c[0] for c in plex.calls] == ["unshare", "share"]


def test_libraries(client, db_session, keys, plex, told):
    ann = _person(db_session, "Ann", days=3, plex_email="ann@example.com")
    base = f"/users/{ann.id}"

    def libraries(titles):
        return _send(client, keys["rw"], "PUT", f"{base}/libraries", {"libraries": titles})

    # An empty list means "all" to Plex: never by accident.
    assert _error(libraries([])) == (422, "invalid_request")
    assert _error(libraries(["Movies", "Moovies"])) == (422, "invalid_request")
    assert libraries(["Movies", "Movies"]).json()["libraries"] == ["Movies"]
    assert plex.calls[-1] == ("share", "ann@example.com", ["Movies"])

    until = (_today() + timedelta(days=5)).isoformat()
    temp = {"libraries": ["Kids"], "until": until, "notify": True}
    more = _send(client, keys["rw"], "POST", f"{base}/temporary-libraries", temp).json()
    assert [(t["title"], t["until"]) for t in more["temporary_libraries"]] == [("Kids", until)]
    assert told == [("libraries", ann.id, ["Kids"])]
    assert _error(_send(client, keys["rw"], "POST", f"{base}/temporary-libraries",
                        {**temp, "libraries": ["Movies"]})) == (409, "not_possible")
    assert _error(_send(client, keys["rw"], "POST", f"{base}/temporary-libraries",
                        {**temp, "until": "2020-01-01"})) == (422, "invalid_request")
    row = more["temporary_libraries"][0]["id"]
    bob = _person(db_session, "Bob")
    assert _error(_send(client, keys["rw"], "DELETE", f"/users/{bob.id}/temporary-libraries/{row}")) \
        == (404, "not_found")
    ended = _send(client, keys["rw"], "DELETE", f"{base}/temporary-libraries/{row}").json()
    assert ended["temporary_libraries"] == []
    plex.down = True
    assert _error(libraries(["Series"])) == (502, "plex_unavailable")


# ---- Notes and labels ----

def test_notes_and_labels(client, db_session, keys, boss):  # noqa: F811
    ann, bob = _person(db_session, "Ann"), _person(db_session, "Bob")
    note = _send(client, keys["rw"], "POST", f"/users/{ann.id}/notes", {"text": " pays late "}).json()["notes"][0]
    assert note["text"] == "pays late" and note["author"] == boss.real_name
    assert _error(_send(client, keys["rw"], "DELETE", f"/users/{bob.id}/notes/{note['id']}")) == (404, "not_found")
    assert _send(client, keys["rw"], "DELETE", f"/users/{ann.id}/notes/{note['id']}").json()["notes"] == []
    assert db_session.exec(select(UserNote)).all() == []

    for person in (ann, bob):
        got = _send(client, keys["rw"], "POST", f"/users/{person.id}/labels", {"label": "Città / amici"}).json()
        assert got["labels"] == ["Città / amici"]
    off = client.delete(f"{API}/users/{ann.id}/labels", params={"label": "città / AMICI"},
                        headers={"X-API-Key": keys["rw"]})
    assert off.json()["labels"] == [] and len(db_session.exec(select(Label)).all()) == 1


def test_the_same_new_label_on_many_at_once(client, db_session, keys, monkeypatch):
    monkeypatch.setattr(throttle, "API_MAX_HITS", 10**9)
    people = [_person(db_session, f"P{n}").id for n in range(8)]

    def tag(user_id):
        while (resp := _send(client, keys["rw"], "POST", f"/users/{user_id}/labels", {"label": "New"})) \
                .status_code == 409:
            pass
        return resp.status_code

    with ThreadPoolExecutor(8) as pool:
        assert set(pool.map(tag, people)) == {200}
    assert len(db_session.exec(select(Label)).all()) == 1


# ---- Invites ----

def test_invites(client, db_session, keys, plex, told):
    plans = {p.slug: p.id for p in db_session.exec(select(Plan)).all()}
    _person(db_session, "Here", plex_email="Here@example.com")
    body = {"email": "New@example.com", "name": "New", "plan_id": plans["trial"], "trial_days": 4,
            "libraries": ["Movies"]}

    def invite(**changes):
        return _send(client, keys["rw"], "POST", "/invites", {**body, **changes})

    for wrong in ({"email": "nope"}, {"manager_id": 9999}, {"plan_id": plans["bronze"]},
                  {"libraries": ["Moovies"]}, {"role": "admin"}):
        assert _error(invite(**wrong)) == (422, "invalid_request"), wrong
    assert _error(invite(email="here@EXAMPLE.com")) == (409, "already_a_user")
    done = invite().json()
    assert done["email_sent"] is True and plex.calls[-1] == ("invite_friend", "New@example.com")
    assert _error(invite(email="new@example.com")) == (409, "already_invited")
    row = db_session.exec(select(Invite)).one()
    assert (row.intended_role, row.trial_days, row.libraries) == (Role.user, 4, '["Movies"]')

    one = f"/invites/{done['id']}"
    assert _send(client, keys["rw"], "POST", f"{one}/extend").json()["email_sent"] is False
    assert _send(client, keys["rw"], "POST", f"{one}/resend").json()["email_sent"] is True
    assert told == [("invite", "New@example.com", False), ("invite", "New@example.com", True)]
    assert _send(client, keys["rw"], "DELETE", one).json() == {"withdrawn_on_plex": True}
    assert _error(_send(client, keys["rw"], "DELETE", one)) == (404, "not_found")


def test_an_invite_gives_the_libraries_of_the_plan(client, db_session, keys, plex, told):
    """An invite with a plan of two libraries gave all of them."""
    plan = db_session.exec(select(Plan).where(Plan.slug == "bronze")).one()
    plan.libraries, plan.active = '["Movies"]', True
    db_session.add(plan)
    settings_store.set_value(db_session, "plex_default_sections", '["Movies", "Series"]')

    def given(email, **body):
        assert _send(client, keys["rw"], "POST", "/invites", {"email": email, "name": "N", **body}).status_code == 200
        return db_session.exec(select(Invite.libraries).where(Invite.email == email)).one()

    assert given("a@example.com", plan_id=plan.id) == '["Movies"]'
    assert given("b@example.com") == '["Movies", "Series"]'
    assert given("c@example.com", plan_id=plan.id, libraries=["Series"]) == '["Series"]'

    # Once in, those of the plan stay the plan's: they follow it when it changes.
    from app.services.invite_activation import activate_pending_invite
    own = [activate_pending_invite(db_session, {"email": f"{x}@example.com"}).shared_libraries for x in "abc"]
    assert own == [None, None, '["Series"]']


def test_an_invite_plex_refuses_leaves_nothing(client, db_session, keys, plex, told):
    plex.down = True
    resp = _send(client, keys["rw"], "POST", "/invites", {"email": "a@example.com", "name": "A"}, idem="k")
    assert _error(resp) == (502, "plex_refused")
    assert db_session.exec(select(Invite)).all() == [] and told == []
    plex.down = False
    resp = _send(client, keys["rw"], "POST", "/invites", {"email": "a@example.com", "name": "A"}, idem="k")
    assert resp.status_code == 200


# ---- What can't be undone ----

def test_removing_people(client, db_session, keys, plex):
    chief = _person(db_session, "Chief", role=Role.admin, plex_email="chief@example.com")
    ann = _person(db_session, "Ann", days=3, plex_email="ann@example.com", manager_id=chief.id)
    off = _send(client, keys["danger"], "POST", f"/users/{ann.id}/remove-from-plex").json()
    assert off["access_suspended"] is True and ("remove_friend", "ann@example.com") in plex.calls
    assert _error(_send(client, keys["danger"], "DELETE", f"/users/{chief.id}?remove_from_plex=true")) == (409, "not_possible")
    assert ("remove_friend", "chief@example.com") not in plex.calls
    # Whether they stay on Plex has to be said.
    assert _error(_send(client, keys["danger"], "DELETE", f"/users/{ann.id}")) == (422, "invalid_request")
    assert _send(client, keys["danger"], "DELETE", f"/users/{ann.id}?remove_from_plex=true").status_code == 200
    assert plex.calls.count(("remove_friend", "ann@example.com")) == 1  # she was off already
    db_session.expire_all()
    assert db_session.get(AppUser, ann.id).is_active is False
    assert _error(_send(client, keys["danger"], "DELETE", f"/users/{ann.id}?remove_from_plex=false")) \
        == (409, "not_possible")

    bob = _person(db_session, "Bob", days=3, plex_email="bob@example.com")
    plex.down = True
    gone = _send(client, keys["danger"], "DELETE", f"/users/{bob.id}?remove_from_plex=true")
    assert _error(gone) == (502, "plex_unavailable")
    db_session.expire_all()
    assert bob.is_active and bob.plex_removed_at is None
    plex.down = False
    left = _send(client, keys["danger"], "DELETE", f"/users/{bob.id}?remove_from_plex=true").json()
    assert left["state"] == "off" and left["removed_from_plex_at"]
    cid = _person(db_session, "Cid", days=3, plex_email="cid@example.com")
    left = _send(client, keys["danger"], "DELETE", f"/users/{cid.id}?remove_from_plex=false").json()
    assert left["state"] == "off" and left["removed_from_plex_at"] is None
    assert ("remove_friend", "cid@example.com") not in plex.calls


def test_broadcast(client, db_session, keys, monkeypatch):
    sent = []
    monkeypatch.setattr("app.services.broadcast.broadcast", _fake_broadcast(sent))
    _person(db_session, "Ann", days=3)
    _person(db_session, "Bob", days=60)

    def send(idem=None, **body):
        return _send(client, keys["danger"], "POST", "/broadcast", {"message": "Hello", **body}, idem=idem)

    everybody = send().json()
    assert everybody["dry_run"] is True and everybody["recipients"] >= 2
    # An address is not enough: no mail server is set up here.
    assert everybody["unreachable"] == everybody["recipients"]
    settings_store.set_value(db_session, "smtp_host", "mail.example.com")
    _person(db_session, "Cid", days=30, plex_email="cid@example.com")
    reached = {p["name"]: p["reachable_by"] for p in send(states=["active", "soon"]).json()["people"]}
    assert reached == {"Ann": [], "Bob": [], "Cid": ["email"]}
    dry = send(states=["soon"]).json()
    assert [p["name"] for p in dry["people"]] == ["Ann"]
    # A label nobody has would leave the filter empty, i.e. everybody.
    assert _error(send(labels=["nobody"])) == (422, "invalid_request")
    assert _error(send(states=["nope"])) == (422, "invalid_request")

    real = {"states": ["soon"], "dry_run": False}
    assert _error(send(**real)) == (422, "idempotency_key_required")
    assert _error(send("b1", **real)) == (409, "recipients_changed")
    assert _error(send("b1", expected_recipients=2, **real)) == (409, "recipients_changed")
    assert sent == []
    for _ in range(2):
        assert send("b1", expected_recipients=1, **real).json()["recipients"] == 1
    assert len(sent) == 1


def _fake_broadcast(sent):
    def run(session, message, *, subject, audience, token):
        session.add(Broadcast(message=message, subject=subject, token=token))
        session.commit()
        sent.append(message)
        return 1
    return run


# ---- Trace, page, odd input ----

def test_the_log_says_which_key(client, db_session, keys, boss, login_as, plex):  # noqa: F811
    ann = _person(db_session, "Ann", days=3)
    _send(client, keys["rw"], "POST", f"/users/{ann.id}/suspend")
    entry = _get(client, keys["ro"], "/audit", user_id=ann.id).json()["items"][0]
    assert entry["action"] == "suspend_access" and entry["detail"] == {"api_key": "key rw"}
    login_as(client, boss.id)
    assert "API: key rw" in client.get("/audit").text
    assert "API: key rw" in client.get(f"/users/{ann.id}/subscription").text
    client.headers["Origin"] = "http://testserver"
    client.post(f"/users/{ann.id}/reactivate")
    with Session(engine) as fresh:  # the site's own lines stay without it
        last = fresh.exec(select(AuditLog).order_by(AuditLog.id.desc())).first()
        assert last.action == "reactivate_access" and "api_key" not in (last.detail or "")


def test_the_settings_page_makes_each_kind(client, db_session, boss, login_as):  # noqa: F811
    login_as(client, boss.id)
    for access in ("ro", "rw", "danger", "admin"):
        client.post("/settings/api/keys", data={
            "name": f"k {access}", "days": "0", "access": access, "current_password": "test-admin-pw"})
    made = db_session.exec(select(ApiKey.name, ApiKey.scope, ApiKey.allow_danger).order_by(ApiKey.id)).all()
    assert [tuple(m) for m in made] == [
        ("k ro", "ro", False), ("k rw", "rw", False), ("k danger", "rw", True)]
    page = client.get("/settings?group=api").text
    assert page.count("af_rw_") == 2 and page.count("af_ro_") == 1 and "/api/v1/mcp" in page


ODD = [None, "", " ", 0, -1, 10**30, 1.5, True, [], {}, "2026-02-30", "0001-01-01", "9999-12-31",
       "x" * 5000, "\x00", "\ud800", "<script>", "' OR 1=1 --", ["x"], [None], {"a": 1}]


def test_every_field_with_odd_values(client, db_session, keys, plex, told, monkeypatch):
    """Whatever arrives: JSON, never a 500."""
    import json as js
    monkeypatch.setattr(throttle, "API_MAX_HITS", 10**9)
    monkeypatch.setattr("app.services.broadcast.broadcast", _fake_broadcast([]))
    monkeypatch.setattr("app.services.mail_service.send_email", lambda *a, **k: None, raising=False)
    ann = _person(db_session, "Ann", days=3, plex_email="ann@example.com")
    api = next(r for r in client.app.routes if getattr(r, "name", "") == "api").app
    models = api.openapi()["components"]["schemas"]
    good = {"reference": "x", "expires_on": "2027-01-01", "until": "2027-01-01", "wont_renew": False,
            "days": 1, "libraries": ["Movies"], "text": "x", "label": "x", "email": "n@example.com",
            "name": "N", "message": "x", "plan_id": 1, "price_per_hour_cents": 25}
    tried = 0
    for path, method, op in _operations(client):
        if method == "get" or "requestBody" not in op or "{" in path.replace("{user_id}", ""):
            continue
        ref = op["requestBody"]["content"]["application/json"]["schema"]
        ref = ref.get("$ref") or ref["allOf"][0]["$ref"]
        model = models[ref.rsplit("/", 1)[1]]
        base = {k: good[k] for k in model.get("required", [])}
        for field in model["properties"]:
            for value in ODD:
                tried += 1
                resp = client.request(
                    method, API + path.replace("{user_id}", str(ann.id)),
                    content=js.dumps({**base, field: value}),
                    headers={"Authorization": f"Bearer {keys['danger']}", "Idempotency-Key": f"odd-{tried}",
                             "Content-Type": "application/json"})
                assert resp.status_code in (200, 404, 409, 422), (path, field, value, resp.text)
                assert resp.headers["content-type"] == "application/json"
        for raw in (b"", b"[]", b"null", b"{", b"\xff", b'"x"', b"[" * 50_000):
            resp = client.request(method, API + path.replace("{user_id}", str(ann.id)), content=raw,
                                  headers={"Authorization": f"Bearer {keys['danger']}"})
            assert resp.status_code in (200, 400, 409, 422), (path, raw[:10], resp.text)
    assert tried > 500

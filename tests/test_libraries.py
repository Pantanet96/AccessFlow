"""People × libraries table, and the "never none" rule of the user page."""
import json

import pytest
from sqlmodel import select

from app import runtime_config
from app.models import AppUser, AuditLog, Plan, Role
from app.services import access_service, plex_service
from app.services import subscriptions as sub_svc

LIVE = [{"key": "1", "title": "Film"}, {"key": "2", "title": "Serie TV"}, {"key": "3", "title": "Anime"}]


@pytest.fixture
def plex(monkeypatch):
    sent = []
    monkeypatch.setattr(plex_service, "list_sections", lambda force=False: LIVE)
    monkeypatch.setattr(plex_service, "share", lambda email, libs: sent.append((email, libs)))
    monkeypatch.setattr(runtime_config, "plex_default_sections", lambda: [])
    return sent


def _mk(session, name, role=Role.user, libs=None, **kw):
    u = AppUser(role=role, real_name=name, plex_email=f"{name.lower()}@ex.com",
                shared_libraries=json.dumps(libs) if libs is not None else None, **kw)
    session.add(u)
    session.commit()
    return u


def _on_plan(session, user, libs):
    plan = session.exec(select(Plan).where(Plan.slug == "bronze")).one()
    plan.libraries = json.dumps(libs)
    session.add(plan)
    session.commit()
    sub_svc.create_subscription(session, user, plan)


def _save(client, *changes):
    r = client.post("/libraries", data={"change": list(changes)}, follow_redirects=False)
    assert r.status_code == 303
    return r.headers["location"]


def _libs(session, user):
    session.expire_all()
    return access_service.libraries_for(session, user)


def test_only_admins(client, db_session, login_as, plex):
    mod = _mk(db_session, "Mod", Role.moderator)
    user = _mk(db_session, "Ugo", libs=["Film"], manager_id=mod.id)
    for viewer in (mod, user):
        login_as(client, viewer.id)
        assert client.get("/libraries").status_code == 403
        r = client.post("/libraries", data={"change": f"{user.id}:2:1"}, follow_redirects=False)
        assert r.status_code == 403
    assert plex == [] and _libs(db_session, user) == ["Film"]


def test_give_and_take_for_several_people(client, db_session, login_as, plex):
    admin = _mk(db_session, "Capo", Role.admin)
    ugo, ada = _mk(db_session, "Ugo", libs=["Film"]), _mk(db_session, "Ada", libs=["Film", "Anime"])
    login_as(client, admin.id)
    assert _save(client, f"{ugo.id}:2:1", f"{ada.id}:3:0", f"{ada.id}:1:1") == "/libraries?n=2&refused=0"
    assert _libs(db_session, ugo) == ["Film", "Serie TV"] and _libs(db_session, ada) == ["Film"]
    assert sorted(plex) == [("ada@ex.com", ["Film"]), ("ugo@ex.com", ["Film", "Serie TV"])]
    page = client.get(f"/users/{ada.id}/subscription").text
    assert "− Anime" in page  # in the history


def test_the_last_library_cannot_be_taken(client, db_session, login_as, plex):
    admin = _mk(db_session, "Capo", Role.admin)
    ugo = _mk(db_session, "Ugo", libs=["Film"])
    login_as(client, admin.id)
    assert _save(client, f"{ugo.id}:1:0") == "/libraries?n=0&refused=1"
    # Same from the user page, where an empty list used to mean "all".
    r = client.post(f"/users/{ugo.id}/libraries", data={}, follow_redirects=False)
    assert "no_library=1" in r.headers["location"]
    assert "sospendi" in client.get(r.headers["location"]).text.lower()
    assert _libs(db_session, ugo) == ["Film"] and plex == []


def test_same_as_the_plan_follows_the_plan_again(client, db_session, login_as, plex):
    admin = _mk(db_session, "Capo", Role.admin)
    ugo = _mk(db_session, "Ugo", libs=["Film", "Anime"])
    _on_plan(db_session, ugo, ["Film", "Serie TV"])
    login_as(client, admin.id)
    page = client.get("/libraries").text
    assert page.count("data-in-plan") == 2 and page.count(" checked") == 2
    _save(client, f"{ugo.id}:2:1", f"{ugo.id}:3:0")
    db_session.expire_all()
    assert ugo.shared_libraries is None
    assert plex == [("ugo@ex.com", ["Film", "Serie TV"])]


def test_never_chosen_means_all(client, db_session, login_as, plex):
    admin = _mk(db_session, "Capo", Role.admin)
    ugo = _mk(db_session, "Ugo")
    login_as(client, admin.id)
    assert client.get("/libraries").text.count(" checked") == 3
    _save(client, f"{ugo.id}:3:0")
    # Written out in full: an empty list would still be "all" for Plex.
    assert _libs(db_session, ugo) == ["Film", "Serie TV"]


def test_suspended_people_are_saved_but_not_shared(client, db_session, login_as, plex):
    admin = _mk(db_session, "Capo", Role.admin)
    ugo = _mk(db_session, "Ugo", libs=["Film"], access_suspended=True)
    login_as(client, admin.id)
    _save(client, f"{ugo.id}:2:1")
    assert plex == [] and _libs(db_session, ugo) == ["Film", "Serie TV"]


def test_ignored_changes(client, db_session, login_as, plex):
    admin = _mk(db_session, "Capo", Role.admin)
    peer = _mk(db_session, "Pari", Role.admin, libs=["Film"])
    ugo = _mk(db_session, "Ugo", libs=["Film"])
    login_as(client, admin.id)
    where = _save(client, f"{peer.id}:2:1", f"{admin.id}:2:1", f"{ugo.id}:99:1", f"{ugo.id}:1:1",
                  "x:1:1", "", "1", f"{ugo.id}:2:maybe")
    assert where == "/libraries?n=0&refused=0" and plex == []
    assert db_session.exec(select(AuditLog).where(AuditLog.action == "set_libraries")).all() == []


def test_plex_unreachable(client, db_session, login_as, monkeypatch):
    def down(force=False):
        raise plex_service.PlexNotConnected("x")

    monkeypatch.setattr(plex_service, "list_sections", down)
    admin = _mk(db_session, "Capo", Role.admin)
    ugo = _mk(db_session, "Ugo", libs=["Film"])
    login_as(client, admin.id)
    assert "libTable" not in client.get("/libraries").text
    assert _save(client, f"{ugo.id}:1:0") == "/libraries?n=0&refused=0"
    assert _libs(db_session, ugo) == ["Film"]

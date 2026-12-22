"""Temporary access to a library: given until a day, announced, taken away."""
import json
from datetime import timedelta

import pytest
from sqlmodel import select

from app import runtime_config
from app.models import (
    AppUser, AuditLog, NotificationLog, NotificationType, Role, TempLibrary, local_date, utcnow,
)
from app.services import (
    access_service, mail_service, notification_preview, notifications, plex_service, temp_access,
)

TITLES = ("Film", "Serie TV", "Film 4K")
LIVE = [{"key": str(i), "title": t} for i, t in enumerate(TITLES, 1)]


@pytest.fixture
def plex(monkeypatch):
    """email -> libraries shared on Plex."""
    state = {}
    monkeypatch.setattr(plex_service, "list_sections", lambda force=False: LIVE)
    monkeypatch.setattr(plex_service, "share", lambda email, libs: state.update({email: list(libs)}))
    monkeypatch.setattr(plex_service, "get_user_sections", lambda email: state.get(email, []))
    monkeypatch.setattr(runtime_config, "plex_default_sections", lambda: [])
    return state


@pytest.fixture
def mails(monkeypatch):
    sent = []
    monkeypatch.setattr(mail_service, "send_email",
                        lambda to, subject, *a, **kw: sent.append((to, subject)) or True)
    return sent


def _mk(session, name, role=Role.user, libs=("Film",), **kw):
    u = AppUser(role=role, real_name=name, plex_email=f"{name.lower()}@ex.com",
                shared_libraries=json.dumps(list(libs)) if libs else None, **kw)
    session.add(u)
    session.commit()
    return u


def _day(n):
    return local_date(utcnow()) + timedelta(days=n)


def _in(n):
    return utcnow() + timedelta(days=n)


def _give(client, user, libs, day):
    r = client.post(f"/users/{user.id}/temp-libraries", follow_redirects=False,
                    data={"libraries": libs, "until": str(day)})
    assert r.status_code == 303
    return "temp_refused" not in r.headers["location"]


@pytest.fixture
def ugo(client, db_session, login_as, plex):
    login_as(client, _mk(db_session, "Capo", Role.admin).id)
    return _mk(db_session, "Ugo")


def test_added_to_the_normal_ones_and_taken_away_alone(client, db_session, ugo, plex, monkeypatch):
    assert _give(client, ugo, ["Film 4K"], _day(5))
    db_session.expire_all()
    assert plex["ugo@ex.com"] == ["Film", "Film 4K"]
    assert json.loads(ugo.shared_libraries) == ["Film"]
    # The last day is included.
    assert temp_access.end_lapsed(db_session, _in(5)) == 0
    access_service.resync_libraries(db_session)
    assert plex["ugo@ex.com"] == ["Film", "Film 4K"]
    assert temp_access.end_lapsed(db_session, _in(6)) == 1
    access_service.resync_libraries(db_session)
    assert plex["ugo@ex.com"] == ["Film"]
    log = db_session.exec(select(AuditLog).where(AuditLog.action == "temp_libraries_end")).one()
    assert log.actor_id is None and "Film 4K" in log.detail


def test_plex_down_at_the_end_is_retried(client, db_session, ugo, plex, monkeypatch):
    _give(client, ugo, ["Film 4K"], _day(1))
    temp_access.end_lapsed(db_session, _in(2))
    with monkeypatch.context() as m:
        def down(email, libs):
            raise RuntimeError("down")
        m.setattr(plex_service, "share", down)
        access_service.resync_libraries(db_session)
    assert plex["ugo@ex.com"] == ["Film", "Film 4K"]
    access_service.resync_libraries(db_session)
    assert plex["ugo@ex.com"] == ["Film"]


def test_move_the_end_and_end_now(client, db_session, ugo, plex):
    _give(client, ugo, ["Film 4K", "Serie TV"], _day(2))
    _give(client, ugo, ["Film 4K"], _day(9))
    rows = {t.title: t for t in access_service.temporary(db_session, ugo.id)}
    assert (rows["Film 4K"].until, rows["Serie TV"].until) == (_day(9), _day(2))
    page = client.get(f"/users/{ugo.id}/subscription").text
    assert page.count("/end\"") == 2
    url = f"/users/{ugo.id}/temp-libraries/{rows['Film 4K'].id}/end"
    for _ in range(2):  # a second click changes nothing
        assert client.post(url, follow_redirects=False).status_code == 303
    assert plex["ugo@ex.com"] == ["Film", "Serie TV"]
    # Someone else's row can't be ended from here.
    ada = _mk(db_session, "Ada")
    client.post(f"/users/{ada.id}/temp-libraries/{rows['Serie TV'].id}/end")
    assert len(access_service.temporary(db_session, ugo.id)) == 1


def test_given_again_before_the_daily_check(client, db_session, ugo, plex):
    db_session.add(TempLibrary(user_id=ugo.id, title="Film 4K", until=_day(-1)))
    db_session.commit()
    assert access_service.libraries_for(db_session, ugo) == ["Film"]
    assert _give(client, ugo, ["Film 4K"], _day(0))
    assert plex["ugo@ex.com"] == ["Film", "Film 4K"]


def test_refused(client, db_session, ugo, plex):
    everything = _mk(db_session, "Ada", libs=None)
    assert not _give(client, ugo, ["Film 4K"], _day(-1))
    assert not _give(client, ugo, ["Film 4K"], "boh")
    assert not _give(client, ugo, [], _day(3))
    assert not _give(client, ugo, ["Film", "Inventata"], _day(3))
    # "All of them": a list of one more would take the others away.
    assert not _give(client, everything, ["Film 4K"], _day(3))
    assert plex == {} and db_session.exec(select(TempLibrary)).all() == []
    page = client.get(f"/users/{ugo.id}/subscription?temp_refused=1").text
    assert "Non dato: scegli almeno una libreria" in page


def test_only_admins(client, db_session, ugo, login_as, plex):
    mod = _mk(db_session, "Mod", Role.moderator)
    ugo.manager_id = mod.id
    db_session.add(ugo)
    db_session.commit()
    login_as(client, mod.id)
    r = client.post(f"/users/{ugo.id}/temp-libraries",
                    data={"libraries": "Film 4K", "until": str(_day(3))}, follow_redirects=False)
    assert r.status_code == 403 and plex == {}


def test_library_table_keeps_the_temporary_ones(client, db_session, ugo, plex):
    _give(client, ugo, ["Film 4K"], _day(5))
    assert client.get("/libraries").text.count("lib-temp") == 1
    client.post("/libraries", data={"change": f"{ugo.id}:2:1"})
    assert plex["ugo@ex.com"] == ["Film", "Serie TV", "Film 4K"]
    # Ticked in the table: from now on it is a normal one.
    client.post("/libraries", data={"change": f"{ugo.id}:3:1"})
    db_session.expire_all()
    assert access_service.temporary(db_session, ugo.id) == []
    assert plex["ugo@ex.com"] == list(TITLES)


def test_suspended_people_get_it_back_with_the_access(client, db_session, ugo, plex, mails):
    ugo.access_suspended = True
    db_session.add(ugo)
    db_session.commit()
    _give(client, ugo, ["Film 4K"], _day(2))
    assert plex == {} and notifications.run_library_end_reminders(db_session) == 0
    access_service.reactivate(db_session, ugo)
    assert plex["ugo@ex.com"] == ["Film", "Film 4K"]


def test_told_once_three_days_before(client, db_session, ugo, plex, mails):
    _give(client, ugo, ["Film 4K", "Serie TV"], _day(6))
    assert notifications.run_library_end_reminders(db_session, _in(2)) == 0
    assert notifications.run_library_end_reminders(db_session, _in(3)) == 1
    assert notifications.run_library_end_reminders(db_session, _in(4)) == 0
    assert len(mails) == 1 and "Film 4K, Serie TV" in mails[0][1]
    # A new date is announced again.
    _give(client, ugo, ["Film 4K"], _day(9))
    assert notifications.run_library_end_reminders(db_session, _in(7)) == 1
    assert "Serie TV" not in mails[1][1]
    # The preview still knows the libraries once they are gone.
    temp_access.end_lapsed(db_session, _in(30))
    logs = db_session.exec(select(NotificationLog).where(
        NotificationLog.type == NotificationType.library_end).order_by(NotificationLog.id)).all()
    assert "Film 4K" in notification_preview.build_preview(db_session, logs[1]).subject
    assert "Serie TV" in notification_preview.build_preview(db_session, logs[0]).subject


def test_told_when_given_only_if_asked(client, db_session, ugo, plex, mails):
    url = f"/users/{ugo.id}/temp-libraries"
    client.post(url, data={"libraries": ["Film", "Film 4K"], "until": str(_day(9))})
    assert mails == []
    for _ in range(2):
        client.post(url, data={"libraries": ["Film", "Film 4K"], "until": str(_day(9)), "notify": "1"})
    assert len(mails) == 2 and mails[0][1].startswith("Film 4K: accesso fino al")
    db_session.expire_all()
    row = db_session.exec(select(NotificationLog).where(
        NotificationLog.type == NotificationType.library_given)).first()
    preview = notification_preview.build_preview(db_session, row)
    assert preview.subject == mails[0][1] and "qualche libreria in più" in preview.html
    # Nothing given, or no access to use it: no message.
    client.post(url, data={"libraries": ["Film"], "until": str(_day(9)), "notify": "1"})
    ugo.access_suspended = True
    db_session.add(ugo)
    db_session.commit()
    client.post(url, data={"libraries": ["Serie TV"], "until": str(_day(9)), "notify": "1"})
    assert len(mails) == 2


def test_nothing_to_say_when_they_keep_it(client, db_session, ugo, plex, mails):
    _give(client, ugo, ["Film 4K"], _day(2))
    ugo.shared_libraries = json.dumps(["Film", "Film 4K"])
    db_session.add(ugo)
    db_session.commit()
    assert notifications.run_library_end_reminders(db_session) == 0 and mails == []


def test_library_deleted_on_plex(client, db_session, ugo, plex):
    _give(client, ugo, ["Film 4K"], _day(5))
    assert access_service.prune_stale_refs(db_session, {"Film", "Serie TV"}) == 1
    assert db_session.exec(select(TempLibrary)).all() == []


def test_history(client, db_session, ugo, plex):
    _give(client, ugo, ["Film 4K"], _day(5))
    assert "Film 4K → " in client.get(f"/users/{ugo.id}/subscription").text

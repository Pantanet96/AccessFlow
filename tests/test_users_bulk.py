"""Bulk actions on the users list."""
import re
from datetime import timedelta

import pytest
from sqlmodel import select

from app.models import AppUser, AuditLog, Role, Subscription, SubscriptionStatus, utcnow
from app.services import mail_service, telegram_service


@pytest.fixture
def outbox(monkeypatch):
    out = []
    monkeypatch.setattr(mail_service, "send_email",
                        lambda to, *a, **k: out.append(to) or True)
    monkeypatch.setattr(telegram_service, "send_message", lambda *a, **k: False)
    return out


def _mk(session, name, role=Role.user, days=None, **kw):
    u = AppUser(role=role, real_name=name, **kw)
    session.add(u)
    session.commit()
    if days is not None:
        session.add(Subscription(user_id=u.id, plan_id=1, status=SubscriptionStatus.active,
                                 expiry_at=utcnow() + timedelta(days=days)))
        session.commit()
    return u


def _post(client, action, users, **data):
    return client.post(f"/users/bulk/{action}", data={"ids": [u.id for u in users], **data},
                       follow_redirects=False)


def test_reminders_go_only_where_they_can_arrive(client, db_session, login_as, outbox):
    admin = _mk(db_session, "Boss", Role.admin)
    ok = _mk(db_session, "Ok", days=5, notify_email="ok@ex.com")
    users = [
        ok,
        _mk(db_session, "NoSub", notify_email="nosub@ex.com"),
        _mk(db_session, "NoChannel", days=5),
        _mk(db_session, "Off", days=5, notify_email="off@ex.com", is_active=False),
    ]
    _mk(db_session, "NotPicked", days=5, notify_email="np@ex.com")
    login_as(client, admin.id)
    r = _post(client, "remind", users)
    assert r.status_code == 303 and r.headers["location"] == "/users?done=remind&n=1"
    assert outbox == ["ok@ex.com"]
    assert len(db_session.exec(
        select(AuditLog).where(AuditLog.action == "send_reminder")).all()) == 1
    assert "Promemoria in partenza (utenti: 1)" in client.get(r.headers["location"]).text


def test_one_failure_does_not_stop_the_others(client, db_session, login_as, outbox, monkeypatch):
    from app.services import notifications

    admin = _mk(db_session, "Boss", Role.admin)
    bad = _mk(db_session, "A bad", days=5, notify_email="bad@ex.com")
    good = _mk(db_session, "B good", days=5, notify_email="good@ex.com")
    bad_id, real = bad.id, notifications.notify_expiry_manual

    def flaky(session, sub):
        if sub.user_id == bad_id:
            raise RuntimeError("boom")
        return real(session, sub)

    monkeypatch.setattr(notifications, "notify_expiry_manual", flaky)
    login_as(client, admin.id)
    _post(client, "remind", [bad, good])
    assert outbox == ["good@ex.com"]


def test_moderator_reaches_only_their_own_users(client, db_session, login_as, outbox):
    mod = _mk(db_session, "Mod", Role.moderator)
    other = _mk(db_session, "Mod2", Role.moderator)
    mine = _mk(db_session, "Mine", days=5, notify_email="mine@ex.com", manager_id=mod.id)
    theirs = _mk(db_session, "Theirs", days=5, notify_email="t@ex.com", manager_id=other.id)
    login_as(client, mod.id)
    _post(client, "remind", [mine, theirs])
    assert outbox == ["mine@ex.com"]
    _post(client, "manager", [mine], manager_id=str(other.id))
    db_session.expire_all()
    assert mine.manager_id == mod.id
    assert 'id="bulkManager"' not in client.get("/users").text


def test_change_manager(client, db_session, login_as):
    admin = _mk(db_session, "Boss", Role.admin)
    peer = _mk(db_session, "Peer", Role.admin)
    mod = _mk(db_session, "Mod", Role.moderator)
    a, b = _mk(db_session, "A"), _mk(db_session, "B", manager_id=mod.id)
    login_as(client, admin.id)
    # b already has them, mod can't manage themselves, a peer is out of reach.
    r = _post(client, "manager", [a, b, mod, peer], manager_id=str(mod.id))
    assert r.headers["location"] == "/users?done=manager&n=1"
    db_session.expire_all()
    assert (a.manager_id, b.manager_id, mod.manager_id, peer.manager_id) == (
        mod.id, mod.id, None, None)
    _post(client, "manager", [a, b], manager_id="none")
    db_session.expire_all()
    assert a.manager_id is None and b.manager_id is None


@pytest.mark.parametrize("value", ["", "999999", "x"])
def test_an_invalid_manager_changes_nothing(client, db_session, login_as, value):
    admin = _mk(db_session, "Boss", Role.admin)
    mod = _mk(db_session, "Mod", Role.moderator)
    a = _mk(db_session, "A", manager_id=mod.id)
    login_as(client, admin.id)
    _post(client, "manager", [a], manager_id=value)
    db_session.expire_all()
    assert a.manager_id == mod.id


def test_plain_user_and_unknown_action(client, db_session, login_as, outbox):
    me = _mk(db_session, "Me", days=5, notify_email="me@ex.com")
    login_as(client, me.id)
    _post(client, "remind", [me])
    assert outbox == []
    login_as(client, _mk(db_session, "Boss", Role.admin).id)
    assert _post(client, "delete", [me]).headers["location"] == "/users"
    db_session.expire_all()
    assert me.is_active


def test_only_manageable_users_can_be_ticked(client, db_session, login_as):
    admin = _mk(db_session, "Boss", Role.admin)
    peer = _mk(db_session, "Peer", Role.admin)
    user = _mk(db_session, "User")
    login_as(client, admin.id)
    ids = set(re.findall(r'data-id="(\d+)"', client.get("/users").text))
    assert str(user.id) in ids and not {str(admin.id), str(peer.id)} & ids

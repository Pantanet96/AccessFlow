"""User history, notes, labels and the "Friends and family?" shortcut."""
from datetime import timedelta

import pytest
from sqlmodel import select

from app.i18n import set_current_locale
from app.models import (
    AppUser, AuditLog, Invite, InviteStatus, Label, NotificationChannel, NotificationLog,
    NotificationType, Plan, Role, Subscription, UserLabel, UserNote, utcnow,
)
from app.services import access_service, audit, broadcast, history, labels, plex_service
from app.services import subscriptions as sub_svc


def _mk(session, name, role=Role.user, **kw):
    u = AppUser(role=role, real_name=name, **kw)
    session.add(u)
    session.commit()
    return u


def _plan(session, slug):
    return session.exec(select(Plan).where(Plan.slug == slug)).one()


@pytest.fixture
def team(db_session):
    admin = _mk(db_session, "Capo", Role.admin)
    mod = _mk(db_session, "Bea", Role.moderator)
    return admin, mod, _mk(db_session, "Davide", manager_id=mod.id, plex_email="Dav@ex.com")


# ---- history ----

def test_history_puts_everything_in_date_order(db_session, team):
    set_current_locale("it")
    admin, mod, user = team
    now = utcnow()
    user.created_at = now - timedelta(days=90)
    invite = Invite(email="dav@ex.com", real_name="Davide", token="t", created_by=admin.id,
                    status=InviteStatus.accepted, created_at=now - timedelta(days=95))
    db_session.add(invite)
    db_session.commit()
    # A renewal of an older subscription still counts.
    for days, slug in ((90, "bronze"), (30, "silver")):
        plan = _plan(db_session, slug)
        sub = sub_svc.create_subscription(db_session, user, plan, start=now - timedelta(days=days))
        sub_svc.record_setup_payment(db_session, sub, plan, actor_id=admin.id,
                                     collected_by=mod.id)
    sub_svc.create_renewal(db_session, sub, actor_id=mod.id, collected_by=mod.id)
    for kw in (
        dict(user_id=user.id, type=NotificationType.expiry_reminder, dedup_key="a",
             channel=NotificationChannel.telegram, sent_at=now - timedelta(days=5)),
        dict(user_id=user.id, type=NotificationType.expiry_reminder, dedup_key="b",
             channel=NotificationChannel.email, sent_at=now - timedelta(days=4),
             status="failed", error="SMTP down"),
        dict(invite_id=invite.id, type=NotificationType.invite, dedup_key="c",
             channel=NotificationChannel.email, sent_at=now - timedelta(days=95)),
    ):
        db_session.add(NotificationLog(**kw))
    db_session.commit()
    audit.record(db_session, admin.id, "assign_manager", "app_user", user.id, {"manager_id": mod.id})
    audit.record(db_session, user.id, "login", "app_user", user.id)

    entries, summary = history.build(db_session, user)
    assert [e["when"] for e in entries] == sorted((e["when"] for e in entries), reverse=True)
    payments = [e for e in entries if e["kind"] == "payments"]
    assert sorted(e["amount"] for e in payments) == [500, 2500, 2500]
    assert any("Bea" in e["detail"] for e in payments)
    messages = [e for e in entries if e["kind"] == "messages"]
    assert [e["failed"] for e in messages] == [True, False, False]
    assert "SMTP down" in messages[0]["detail"]
    assert messages[-1]["preview"] is None  # the invite email: no user to scope it by
    access = [e for e in entries if e["kind"] == "access"]
    assert "Bea" in [e["detail"] for e in access]  # the new manager, by name
    assert len(access) == 3  # manager, accepted, invited: the sign-in is left out

    assert summary["paid_cents"] == 3000 and summary["paid_count"] == 2
    assert summary["last_payment"]["amount"] == 2500
    assert summary["last_message"]["when"] == now - timedelta(days=5)
    assert summary["since"] == now - timedelta(days=90)


def test_history_of_a_new_user(db_session, team):
    entries, summary = history.build(db_session, team[2])
    assert len(entries) == 1
    assert summary["paid_cents"] == 0 and summary["last_payment"] is None
    assert summary["last_message"] is None


def test_automatic_suspension_is_in_the_history(db_session, team, monkeypatch):
    monkeypatch.setattr(plex_service, "unshare", lambda *a, **k: None)
    user = team[2]
    sub = sub_svc.create_subscription(db_session, user, _plan(db_session, "bronze"))
    sub.expiry_at = utcnow() - timedelta(days=3)
    db_session.add(sub)
    db_session.commit()
    assert access_service.reconcile_all(db_session) == 1
    row = db_session.exec(select(AuditLog).where(AuditLog.action == "suspend_access")).one()
    assert row.actor_id is None and row.target_id == str(user.id)


# ---- notes ----

def test_notes_are_for_the_managers_only(client, db_session, login_as, team):
    admin, mod, user = team
    url = f"/users/{user.id}/subscription"
    login_as(client, mod.id)
    client.post(f"/users/{user.id}/notes", data={"text": "  paga <b>in contanti</b> "})
    page = client.get(url).text
    assert "paga &lt;b&gt;in contanti&lt;/b&gt;" in page
    login_as(client, user.id)
    page = client.get(url).text
    assert "in contanti" not in page and 'id="notes"' not in page
    r = client.post(f"/users/{user.id}/notes", data={"text": "x"}, follow_redirects=False)
    assert r.status_code == 403
    other = _mk(db_session, "Altro", Role.moderator)
    login_as(client, other.id)
    r = client.post(f"/users/{user.id}/notes", data={"text": "x"}, follow_redirects=False)
    assert r.status_code == 403
    assert len(db_session.exec(select(UserNote)).all()) == 1
    # The activity log says that, not what.
    row = db_session.exec(select(AuditLog).where(AuditLog.action == "add_note")).one()
    assert row.detail is None


def test_a_moderator_deletes_only_their_own_notes(client, db_session, login_as, team):
    admin, mod, user = team
    for author in (admin, mod):
        db_session.add(UserNote(user_id=user.id, author_id=author.id, text=author.real_name))
    db_session.commit()
    by_admin, by_mod = db_session.exec(select(UserNote).order_by(UserNote.id)).all()
    login_as(client, mod.id)
    assert client.post(f"/users/{user.id}/notes/{by_admin.id}/delete",
                       follow_redirects=False).status_code == 403
    client.post(f"/users/{user.id}/notes/{by_mod.id}/delete")
    # A note reached through another user's address stays.
    login_as(client, admin.id)
    client.post(f"/users/{mod.id}/notes/{by_admin.id}/delete")
    db_session.expire_all()
    assert [n.text for n in db_session.exec(select(UserNote)).all()] == ["Capo"]


def test_empty_note_is_ignored(client, db_session, login_as, team):
    login_as(client, team[0].id)
    client.post(f"/users/{team[2].id}/notes", data={"text": "   \n "})
    assert db_session.exec(select(UserNote)).all() == []


# ---- labels ----

def test_labels_ignore_case_and_vanish_with_the_last_user(db_session, team):
    _, mod, user = team
    second = _mk(db_session, "Ugo")
    assert labels.add(db_session, [user], "  Università   serale ") == [user]
    assert labels.add(db_session, [user, second], "UNIVERSITÀ SERALE") == [second]
    label = db_session.exec(select(Label)).one()
    assert label.name == "Università serale"
    assert labels.add(db_session, [user], "   ") == []
    assert labels.remove(db_session, [user], label) == [user]
    assert labels.remove(db_session, [user], label) == []
    assert db_session.exec(select(Label)).one()
    assert labels.remove(db_session, [second], label) == [second]
    assert db_session.exec(select(Label)).all() == []


def test_label_from_the_user_page(client, db_session, login_as, team):
    admin, mod, user = team
    login_as(client, mod.id)
    client.post(f"/users/{user.id}/labels", data={"name": "palestra"})
    label = db_session.exec(select(Label)).one()
    assert "palestra" in client.get(f"/users/{user.id}/subscription").text
    assert f'data-labels="{label.id}"' in client.get("/users").text
    login_as(client, user.id)
    assert "palestra" not in client.get(f"/users/{user.id}/subscription").text
    login_as(client, mod.id)
    client.post(f"/users/{user.id}/labels/{label.id}/remove")
    db_session.expire_all()
    assert db_session.exec(select(UserLabel)).all() == []


def test_labels_are_not_shown_to_the_person_or_to_other_managers(client, db_session, login_as, team):
    admin, mod, user = team
    other = _mk(db_session, "Altro", Role.moderator)
    labels.add(db_session, [mod], "ritardatario")
    labels.add(db_session, [user], "palestra")
    login_as(client, mod.id)
    page = client.get("/users").text
    assert "palestra" in page and "ritardatario" not in page
    login_as(client, other.id)
    assert "palestra" not in client.get("/users").text


def test_bulk_label(client, db_session, login_as, team):
    admin, mod, user = team
    not_mine = _mk(db_session, "NonMio")
    login_as(client, mod.id)
    ids = [user.id, not_mine.id]
    r = client.post("/users/bulk/label", data={"ids": ids, "label": "gym"}, follow_redirects=False)
    assert r.headers["location"] == "/users?done=label&n=1"
    assert [ul.user_id for ul in db_session.exec(select(UserLabel)).all()] == [user.id]
    r = client.post("/users/bulk/label", data={"ids": ids, "label": "GYM", "mode": "remove"},
                    follow_redirects=False)
    assert r.headers["location"] == "/users?done=label&n=1"
    db_session.expire_all()
    assert db_session.exec(select(Label)).all() == []
    actions = db_session.exec(select(AuditLog.action)).all()
    assert actions.count("add_label") == 1 and actions.count("remove_label") == 1


def test_broadcast_to_a_label(client, db_session, login_as, team):
    admin, mod, user = team
    labels.add(db_session, [user], "palestra")
    label = db_session.exec(select(Label)).one()
    audience = broadcast.Audience(labels=[label.id])
    assert broadcast.recipients(db_session, audience) == [user]
    assert not audience.is_everyone
    # Together with a role it is still a narrowed audience, not "all users".
    assert broadcast.Audience(roles=[Role.user], labels=[label.id]).single_role is None
    login_as(client, admin.id)
    page = client.post("/broadcast", data={"message": "ciao", "label": label.id}).text
    assert f'name="label" value="{label.id}"' in page and "Davide" in page


# ---- friends and family ----

def test_friends_and_family_only_without_a_plan(client, db_session, login_as, team):
    admin, mod, user = team
    login_as(client, admin.id)
    assert f'/users/{user.id}/friends' in client.get("/").text
    assert f'/users/{user.id}/friends' in client.get("/users").text
    r = client.post(f"/users/{user.id}/friends", data={"next": "/"}, follow_redirects=False)
    assert r.headers["location"] == "/"
    sub = sub_svc.get_current_subscription(db_session, user.id)
    assert sub.plan_id == _plan(db_session, "family_friends").id and sub.expiry_at is None
    # Whoever pays keeps their plan, even if the click comes late.
    payer = _mk(db_session, "Paga")
    paid = sub_svc.create_subscription(db_session, payer, _plan(db_session, "bronze"))
    client.post(f"/users/{payer.id}/friends")
    assert sub_svc.get_current_subscription(db_session, payer.id).id == paid.id


def test_assign_plan_leads_to_the_plan_form(client, db_session, login_as, team):
    admin, mod, user = team
    link = f'href="/users/{user.id}/subscription#plan"'
    for viewer in (admin, mod):  # a moderator assigns paid plans to their users
        login_as(client, viewer.id)
        assert link in client.get("/").text
        page = client.get(f"/users/{user.id}/subscription").text
        assert link in page and 'id="plan"' in page
    login_as(client, admin.id)
    assert link in client.get("/users").text
    login_as(client, user.id)
    assert link not in client.get(f"/users/{user.id}/subscription").text


def test_plex_username_beside_who_has_no_plan(client, db_session, login_as, team):
    admin, mod, user = team
    user.plex_username = "davidep77"
    db_session.add(user)
    db_session.commit()
    login_as(client, admin.id)
    assert "@davidep77" in client.get("/").text
    notice = client.get("/users").text.split('class="users-toolbar"')[0]
    assert "@davidep77" in notice


def test_moderators_cannot_give_free_access(client, db_session, login_as, team):
    admin, mod, user = team
    login_as(client, mod.id)
    assert "/friends" not in client.get("/").text + client.get("/users").text
    r = client.post(f"/users/{user.id}/friends", follow_redirects=False)
    assert r.status_code == 403
    client.post("/users/bulk/friends", data={"ids": [user.id]})
    assert db_session.exec(select(Subscription)).all() == []


def test_friends_and_family_gives_access_back(db_session, team, monkeypatch):
    shared = []
    monkeypatch.setattr(plex_service, "share", lambda email, libs: shared.append(email))
    user = team[2]
    user.access_suspended = True
    db_session.add(user)
    db_session.commit()
    assert access_service.add_to_friends(db_session, user, None)
    assert shared == ["Dav@ex.com"] and not user.access_suspended


def test_bulk_friends_and_missing_plan(client, db_session, login_as, team):
    admin, mod, user = team
    login_as(client, admin.id)
    r = client.post("/users/bulk/friends", data={"ids": [user.id, mod.id]}, follow_redirects=False)
    assert r.headers["location"] == "/users?done=friends&n=1"
    plan = _plan(db_session, "family_friends")
    plan.active = False
    db_session.add(plan)
    db_session.commit()
    late = _mk(db_session, "Tardi")
    assert f"/users/{late.id}/friends" not in client.get("/users").text
    assert not access_service.add_to_friends(db_session, late, admin.id)

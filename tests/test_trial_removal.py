"""A trial or plan that ran out REMOVAL_AFTER_DAYS ago without renewal: managers and
admins are told, once, to take the user off the Plex server."""
from datetime import timedelta

from sqlmodel import select

import app.services.mail_service as mail_service
import app.services.plex_service as plex_service
import app.services.telegram_service as telegram_service
from app.models import AppUser, NotificationLog, Plan, Renewal, Role, Subscription, SubscriptionStatus, utcnow
from app.services import access_service, notifications as notif, removals


def _plan(session, slug):
    return session.exec(select(Plan).where(Plan.slug == slug)).one()


def _staff(session, role, name, email, telegram_id=None):
    u = AppUser(role=role, real_name=name, notify_email=email, telegram_id=telegram_id)
    session.add(u)
    session.commit()
    session.refresh(u)
    return u


def _trial_user(session, name, *, days_over, manager_id=None, plan="trial", **kw):
    u = AppUser(
        role=Role.user, real_name=name, manager_id=manager_id,
        plex_email=f"{name.lower()}@ex.com", **kw,
    )
    session.add(u)
    session.commit()
    session.refresh(u)
    s = Subscription(
        user_id=u.id, plan_id=_plan(session, plan).id,
        start_at=utcnow() - timedelta(days=days_over + 7),
        expiry_at=utcnow() - timedelta(days=days_over),
        status=SubscriptionStatus.expired if days_over > 0 else SubscriptionStatus.active,
    )
    session.add(s)
    session.commit()
    return u, s


def _capture(monkeypatch):
    sent = {"email": [], "tg": []}
    monkeypatch.setattr(
        mail_service, "send_email",
        lambda to, subj, body, html=None, **kw: sent["email"].append((to, subj)) or True,
    )
    monkeypatch.setattr(
        telegram_service, "send_message",
        lambda chat, text, parse_mode=None: sent["tg"].append(chat) or True,
    )
    return sent


# ---- which trials are due ----

def test_due_only_after_the_threshold(db_session):
    early, _ = _trial_user(db_session, "Early", days_over=14)
    due, _ = _trial_user(db_session, "Due", days_over=15)
    rows = removals.due(db_session, [early, due])
    assert [r["user"].id for r in rows] == [due.id]
    assert rows[0]["days_over"] == 15


def test_not_due_when_removed_free_or_off_plex(db_session):
    removed, _ = _trial_user(db_session, "Removed", days_over=20, plex_removed_at=utcnow())
    paid, psub = _trial_user(db_session, "Paid", days_over=20, plan="bronze")
    db_session.add(Renewal(subscription_id=psub.id, plan_id=psub.plan_id))  # about to pay
    gone, _ = _trial_user(db_session, "Gone", days_over=20)
    gone.is_active = False
    no_plex, _ = _trial_user(db_session, "NoPlex", days_over=20)
    no_plex.plex_email = None
    db_session.commit()
    assert removals.due(db_session, [removed, paid, gone, no_plex]) == []


# ---- the reminder ----

def test_reminder_goes_to_manager_and_admins_once(db_session, monkeypatch):
    sent = _capture(monkeypatch)
    mod = _staff(db_session, Role.moderator, "Mod", "mod@ex.com", telegram_id="42")
    admin = _staff(db_session, Role.admin, "Adm", "adm@ex.com")
    other_mod = _staff(db_session, Role.moderator, "Other", "other@ex.com")
    _trial_user(db_session, "Lapsed", days_over=16, manager_id=mod.id)

    assert notif.run_removal_reminders(db_session) == 3
    to = {addr for addr, _ in sent["email"]}
    assert {"mod@ex.com", "adm@ex.com"} <= to
    assert "other@ex.com" not in to
    assert sent["tg"] == ["42"]
    assert all("Lapsed" in subj for _, subj in sent["email"])

    # Next day's scan: already told.
    assert notif.run_removal_reminders(db_session) == 0
    assert admin.id in {
        r.user_id for r in db_session.exec(select(NotificationLog)).all()
    }


def test_extended_then_lapsed_again_reminds_again(db_session, monkeypatch):
    sent = _capture(monkeypatch)
    _staff(db_session, Role.admin, "Adm2", "adm2@ex.com")
    _, sub = _trial_user(db_session, "Twice", days_over=15)
    assert notif.run_removal_reminders(db_session) == 1
    # A new expiry is a new trial period: its own reminder.
    sub.expiry_at = sub.expiry_at - timedelta(days=1)
    db_session.add(sub)
    db_session.commit()
    assert notif.run_removal_reminders(db_session) == 1
    assert len(sent["email"]) == 2


# ---- the removed marker ----

def test_remove_from_plex_marks_and_reactivate_clears(db_session, monkeypatch):
    monkeypatch.setattr(plex_service, "remove_friend", lambda email: None)
    monkeypatch.setattr(plex_service, "share", lambda email, sections: None)
    u, _ = _trial_user(db_session, "Marker", days_over=20)
    access_service.remove_from_plex(db_session, u)
    assert u.plex_removed_at is not None
    access_service.reactivate(db_session, u)
    assert u.plex_removed_at is None


def test_history_preview_rebuilds_the_reminder(db_session, monkeypatch):
    from app.services.notification_preview import build_preview

    _capture(monkeypatch)
    _staff(db_session, Role.admin, "AdmPrev", "prev@ex.com")
    _trial_user(db_session, "Preview", days_over=18)
    notif.run_removal_reminders(db_session)
    log = db_session.exec(
        select(NotificationLog).where(NotificationLog.dedup_key.startswith("trialrm:"))
    ).first()
    p = build_preview(db_session, log)
    assert p.available and "Preview" in p.html


# ---- worklist ----

def test_worklist_lists_lapsed_trial_until_removed(client, db_session, login_as, monkeypatch):
    from app.services.worklist import build_worklist

    monkeypatch.setattr(plex_service, "remove_friend", lambda email: None)
    mod = _staff(db_session, Role.moderator, "ModWl", "modwl@ex.com")
    other = _staff(db_session, Role.moderator, "OtherWl", "otherwl@ex.com")
    u, _ = _trial_user(db_session, "Lingering", days_over=20, manager_id=mod.id)

    assert [r["user"].id for r in build_worklist(db_session, mod)["to_remove"]] == [u.id]
    assert build_worklist(db_session, other)["to_remove"] == []

    login_as(client, mod.id)
    page = client.get("/").text
    assert f"/users/{u.id}/subscription#panel-accesso" in page

    access_service.remove_from_plex(db_session, u)
    assert build_worklist(db_session, mod)["to_remove"] == []

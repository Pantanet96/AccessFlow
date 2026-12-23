"""Alerts around renewals: request -> manager, payment -> user."""
from datetime import timedelta

import pytest
from sqlmodel import select

from app.models import (
    AppUser, NotificationChannel, NotificationLog, NotificationType, Plan, Renewal, RenewalStatus, Role,
    local_date, utcnow,
)
from app.services import access_service, mail_service, notification_preview, telegram_service
from app.services import subscriptions as svc


@pytest.fixture
def outbox(monkeypatch):
    out = []
    monkeypatch.setattr(mail_service, "send_email",
                        lambda to, subject, text, **k: out.append((to, subject, text)) or True)
    monkeypatch.setattr(telegram_service, "send_message",
                        lambda chat, text, **k: out.append((chat, "", text)) or True)
    monkeypatch.setattr(access_service, "reactivate", lambda session, user: None)
    return out


def _mk(session, role, name, **kw):
    u = AppUser(role=role, real_name=name, notify_email=f"{name.lower()}@ex.com", **kw)
    session.add(u)
    session.commit()
    session.refresh(u)
    return u


def _setup(session, **user_kw):
    mgr = _mk(session, Role.moderator, "Mgr", telegram_id="777")
    user = _mk(session, Role.user, "Payer", manager_id=mgr.id, **user_kw)
    plan = session.exec(select(Plan).where(Plan.slug == "bronze")).one()
    return mgr, user, svc.create_subscription(session, user, plan)


def _request(client, sub, **data):
    r = client.post(f"/subscriptions/{sub.id}/request-renewal", data=data,
                    follow_redirects=False)
    assert r.status_code == 303


def test_request_alerts_the_manager_on_both_channels(client, db_session, login_as, outbox):
    mgr, user, sub = _setup(db_session)
    login_as(client, user.id)
    _request(client, sub, causale="PayPal 12/06", periods="2")
    assert [o[0] for o in outbox] == ["mgr@ex.com", "777"]
    email, telegram = outbox
    assert email[1] == "Payer ha chiesto il rinnovo"
    assert "PayPal 12/06" in email[2] and "10,00 €" in email[2]
    assert "per 2 periodi" in telegram[2]


def test_cancel_and_ask_again_does_not_flood_the_manager(client, db_session, login_as, outbox):
    _, user, sub = _setup(db_session)
    login_as(client, user.id)
    for _ in range(3):
        _request(client, sub)
        db_session.expire_all()
        renewal = svc.get_pending_renewal(db_session, sub.id)
        client.post(f"/renewals/{renewal.id}/delete")
    assert len(outbox) == 2  # one email, one Telegram


@pytest.mark.parametrize("manager", ["none", "inactive"])
def test_without_an_active_manager_the_admins_are_told(
        client, db_session, login_as, outbox, manager):
    mgr, user, sub = _setup(db_session)
    _mk(db_session, Role.admin, "Boss")
    if manager == "none":
        user.manager_id = None
        db_session.add(user)
    else:
        mgr.is_active = False
        db_session.add(mgr)
    db_session.commit()
    login_as(client, user.id)
    _request(client, sub)
    assert "boss@ex.com" in [o[0] for o in outbox]
    assert "mgr@ex.com" not in [o[0] for o in outbox]


def test_payment_confirms_the_new_expiry_to_the_user_once(client, db_session, login_as, outbox):
    mgr, user, sub = _setup(db_session)
    renewal = svc.create_renewal(db_session, sub, actor_id=mgr.id, collected_by=mgr.id)
    login_as(client, mgr.id)
    r = client.post(f"/renewals/{renewal.id}/pay", data={"causale": "cash"},
                    follow_redirects=False)
    assert r.status_code == 303
    assert client.post(f"/renewals/{renewal.id}/pay", data={"causale": "cash"}).status_code == 400
    db_session.expire_all()
    assert [o[0] for o in outbox] == ["payer@ex.com"]
    assert str(local_date(sub.expiry_at).year) in outbox[0][1]
    assert "Pagamento registrato" in outbox[0][1]


def test_channel_opt_out_is_respected(client, db_session, login_as, outbox):
    mgr, user, sub = _setup(db_session, notify_via_email=False)
    renewal = svc.create_renewal(db_session, sub, actor_id=mgr.id, collected_by=mgr.id)
    login_as(client, mgr.id)
    client.post(f"/renewals/{renewal.id}/pay", data={"causale": "cash"})
    assert outbox == []


def test_a_mail_server_down_does_not_undo_the_renewal(client, db_session, login_as, monkeypatch):
    def down(*a, **k):
        raise OSError("smtp down")

    monkeypatch.setattr(mail_service, "send_email", down)
    monkeypatch.setattr(telegram_service, "send_message", lambda *a, **k: False)
    _, user, sub = _setup(db_session)
    login_as(client, user.id)
    _request(client, sub)
    db_session.expire_all()
    assert svc.get_pending_renewal(db_session, sub.id) is not None
    logs = db_session.exec(select(NotificationLog)).all()
    assert {(log.type, log.status) for log in logs} == {(NotificationType.renewal_request, "failed")}


def test_history_preview(client, db_session, login_as, outbox):
    mgr, user, sub = _setup(db_session)
    login_as(client, user.id)
    _request(client, sub, causale="PayPal 12/06")
    db_session.expire_all()
    log = db_session.exec(select(NotificationLog)).first()
    preview = notification_preview.build_preview(db_session, log)
    assert preview.available and "PayPal 12/06" in preview.html

    renewal = db_session.exec(select(Renewal)).one()
    svc.mark_renewal_paid(db_session, renewal, causale="x")
    assert renewal.status == RenewalStatus.paid
    paid = NotificationLog(user_id=user.id, subscription_id=sub.id, channel=NotificationChannel.email,
                           type=NotificationType.renewal_paid, dedup_key="t",
                           sent_at=utcnow() + timedelta(seconds=1))
    assert "Pagamento registrato" in notification_preview.build_preview(db_session, paid).subject

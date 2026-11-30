"""Notification content preview: regenerated on demand from the log row."""
from sqlmodel import select

import app.services.telegram_service as telegram_service
from app.models import (
    AppUser,
    Broadcast,
    NotificationLog,
    NotificationType,
    Role,
)
from app.services.broadcast import broadcast


def _user(session, name, **kw):
    u = AppUser(role=Role.user, real_name=name, **kw)
    session.add(u)
    session.commit()
    session.refresh(u)
    return u


def test_broadcast_logs_carry_broadcast_id(db_session, monkeypatch):
    monkeypatch.setattr(telegram_service, "send_message", lambda *a, **k: True)
    _user(db_session, "Tg", telegram_id="123", notify_via_telegram=True,
          notify_via_email=False)
    broadcast(db_session, "Ciao a tutti")
    b = db_session.exec(select(Broadcast).where(Broadcast.message == "Ciao a tutti")).one()
    rows = db_session.exec(
        select(NotificationLog).where(NotificationLog.type == NotificationType.broadcast)
    ).all()
    assert rows
    assert all(r.broadcast_id == b.id for r in rows)


# ---- build_preview ----------------------------------------------------------
import secrets
from datetime import timedelta

from app.models import (
    Invite,
    NotificationChannel,
    Plan,
    Subscription,
    SubscriptionStatus,
    local_date,
    utcnow,
)
from app.services.notification_preview import build_preview, telegram_to_html


def _plan(session, slug="bronze"):
    return session.exec(select(Plan).where(Plan.slug == slug)).one()


def _sub(session, user, plan, days_left):
    s = Subscription(user_id=user.id, plan_id=plan.id,
                     expiry_at=utcnow() + timedelta(days=days_left),
                     status=SubscriptionStatus.active)
    session.add(s)
    session.commit()
    session.refresh(s)
    return s


def _log(session, **kw):
    kw.setdefault("dedup_key", f"test:{secrets.token_hex(6)}")
    row = NotificationLog(**kw)
    session.add(row)
    session.commit()
    session.refresh(row)
    return row


def _expiry_row(session, user, sub, channel, *, sent_days_ago=0, key=None):
    exp = local_date(sub.expiry_at).isoformat()
    ch = channel.value
    return _log(
        session, user_id=user.id, subscription_id=sub.id,
        type=NotificationType.expiry_reminder, channel=channel,
        dedup_key=key or f"exp:{sub.id}:3:{exp}:user:{ch}",
        sent_at=utcnow() - timedelta(days=sent_days_ago),
    )


def test_expiry_email_preview_uses_days_at_send_time(db_session):
    u = _user(db_session, "Mario Rossi", plex_email="m@example.com", locale="it")
    sub = _sub(db_session, u, _plan(db_session), days_left=1)
    row = _expiry_row(db_session, u, sub, NotificationChannel.email, sent_days_ago=2)
    p = build_preview(db_session, row)
    assert p.available and p.channel == "email"
    assert p.subject
    assert p.subject == "Il tuo abbonamento Bronze scade tra 3 giorni"
    assert "/unsubscribe/" not in p.html


def test_overdue_telegram_preview_is_readable(db_session):
    u = _user(db_session, "Lucia.Bianchi", telegram_id="9", locale="it")
    sub = _sub(db_session, u, _plan(db_session), days_left=-1)
    exp = local_date(sub.expiry_at).isoformat()
    row = _log(db_session, user_id=u.id, subscription_id=sub.id,
               type=NotificationType.overdue_reminder,
               channel=NotificationChannel.telegram,
               dedup_key=f"ovd:{sub.id}:-1:{exp}:user:telegram")
    p = build_preview(db_session, row)
    assert p.available and p.channel == "telegram"
    assert "Lucia.Bianchi" in p.telegram_html
    assert "\\" not in p.telegram_html


def test_failed_reminder_row_falls_back_to_current_expiry(db_session):
    u = _user(db_session, "Fail", plex_email="f@example.com")
    sub = _sub(db_session, u, _plan(db_session), days_left=3)
    row = _expiry_row(db_session, u, sub, NotificationChannel.email,
                      key=f"fail:{secrets.token_hex(8)}")
    assert build_preview(db_session, row).available


def test_welcome_preview_has_no_live_telegram_link(db_session, monkeypatch):
    from app import runtime_config

    monkeypatch.setattr(runtime_config, "telegram_config",
                        lambda: {"username": "mybot", "token": "x"})
    u = _user(db_session, "Nuovo", plex_email="n@example.com", telegram_id="5")
    sub = _sub(db_session, u, _plan(db_session), days_left=30)
    for ch in (NotificationChannel.email, NotificationChannel.telegram):
        row = _log(db_session, user_id=u.id, subscription_id=sub.id,
                   type=NotificationType.welcome, channel=ch)
        p = build_preview(db_session, row)
        assert p.available
        assert "start=" not in p.html + p.text + p.telegram_html


def test_manager_digest_preview_lists_managed_users(db_session):
    mgr = AppUser(role=Role.moderator, real_name="Capo", plex_email="c@example.com")
    db_session.add(mgr)
    db_session.commit()
    db_session.refresh(mgr)
    u = _user(db_session, "Gestito Uno", manager_id=mgr.id)
    _sub(db_session, u, _plan(db_session), days_left=2)
    row = _log(db_session, user_id=mgr.id, type=NotificationType.manager_digest,
               channel=NotificationChannel.email)
    p = build_preview(db_session, row)
    assert p.available
    assert "Gestito Uno" in p.html


def test_invite_preview_available_only_while_invite_exists(db_session):
    inv = Invite(email="new@example.com", real_name="Invitato",
                 token=secrets.token_hex(8))
    db_session.add(inv)
    db_session.commit()
    db_session.refresh(inv)
    row = _log(db_session, invite_id=inv.id, type=NotificationType.invite,
               channel=NotificationChannel.email)
    assert build_preview(db_session, row).available
    db_session.delete(inv)
    db_session.commit()
    assert build_preview(db_session, row).available is False


def test_broadcast_preview_by_id_and_by_time(db_session):
    u = _user(db_session, "B")
    old = Broadcast(message="Vecchio annuncio", created_at=utcnow() - timedelta(hours=2))
    new = Broadcast(message="Nuovo *annuncio*", created_at=utcnow() - timedelta(minutes=5))
    db_session.add_all([old, new])
    db_session.commit()
    by_id = _log(db_session, user_id=u.id, type=NotificationType.broadcast,
                 channel=NotificationChannel.email, broadcast_id=old.id)
    p = build_preview(db_session, by_id)
    assert p.available and p.text == "Vecchio annuncio" and p.subject
    by_time = _log(db_session, user_id=u.id, type=NotificationType.broadcast,
                   channel=NotificationChannel.telegram,
                   sent_at=utcnow() - timedelta(minutes=4))
    p = build_preview(db_session, by_time)
    # Broadcast Telegram goes out as plain text: asterisks stay literal.
    assert p.telegram_html == "Nuovo *annuncio*"
    too_old = _log(db_session, user_id=u.id, type=NotificationType.broadcast,
                   channel=NotificationChannel.telegram,
                   sent_at=utcnow() - timedelta(days=1))
    assert build_preview(db_session, too_old).available is False


def test_missing_subscription_is_unavailable(db_session):
    u = _user(db_session, "Gone", plex_email="g@example.com")
    sub = _sub(db_session, u, _plan(db_session), days_left=3)
    row = _expiry_row(db_session, u, sub, NotificationChannel.email)
    row.subscription_id = None  # FK: a deleted sub leaves no id behind
    db_session.add(row)
    db_session.commit()
    assert build_preview(db_session, row).available is False


def test_blank_template_is_unavailable(db_session, monkeypatch):
    import app.services.notification_preview as np

    monkeypatch.setattr(np, "render_telegram", lambda *a, **k: "")
    u = _user(db_session, "Blank", telegram_id="1")
    sub = _sub(db_session, u, _plan(db_session), days_left=3)
    row = _expiry_row(db_session, u, sub, NotificationChannel.telegram)
    assert build_preview(db_session, row).available is False


def test_telegram_to_html():
    assert telegram_to_html("*Ciao* \\- prova [link](https://x.y)") == (
        '<b>Ciao</b> - prova <a href="https://x.y">link</a>'
    )
    assert telegram_to_html("_it_ <script>") == "<i>it</i> &lt;script&gt;"

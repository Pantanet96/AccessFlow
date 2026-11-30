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

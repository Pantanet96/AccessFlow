"""Manual broadcast (Telegram, email, push) to active users with a linked channel."""
import logging
import secrets
from dataclasses import dataclass, field

from sqlmodel import Session, select

from app.models import (
    AppUser,
    Broadcast,
    NotificationChannel,
    NotificationLog,
    NotificationType,
    Role,
)
from app.services import labels, mail_service, push, push_texts, telegram_service, unsubscribe
from app.services import users as users_svc
from app.services.notification_templates import render_message
from app.services.user_status import user_state

log = logging.getLogger("pum.broadcast")

_EMAIL_SUBJECT = {
    "it": "Comunicazione",
    "en": "Announcement",
    "fr": "Annonce",
    "de": "Mitteilung",
    "es": "Aviso",
    "pt": "Comunicado",
}


def _log_result(session, user_id, channel, nonce, *, broadcast_id=None,
                error=None) -> bool:
    session.add(
        NotificationLog(
            user_id=user_id,
            broadcast_id=broadcast_id,
            type=NotificationType.broadcast,
            channel=channel,
            dedup_key=(
                f"fail:{secrets.token_hex(8)}" if error
                else f"broadcast:{nonce}:{user_id}:{channel.value}"
            ),
            status="failed" if error else "sent",
            error=error,
        )
    )
    return error is None


MAX_LENGTH = 4000  # Telegram refuses a message past 4096 characters
MAX_SUBJECT = 120


def subject_for(subject: str | None, locale: str) -> str:
    return subject or _EMAIL_SUBJECT.get(locale, _EMAIL_SUBJECT["it"])


@dataclass
class Audience:
    """Filters of a broadcast. Values of one filter are alternatives, the
    filters add up; an empty one means "any". Manager 0 = no manager."""
    roles: list[Role] = field(default_factory=list)
    states: list[str] = field(default_factory=list)
    plans: list[int] = field(default_factory=list)
    managers: list[int] = field(default_factory=list)
    labels: list[int] = field(default_factory=list)

    @property
    def single_role(self) -> Role | None:
        """The role, when that is the only filter."""
        if len(self.roles) == 1 and not (
                self.states or self.plans or self.managers or self.labels):
            return self.roles[0]
        return None

    @property
    def is_everyone(self) -> bool:
        return not (self.roles or self.states or self.plans or self.managers
                    or self.labels)


def recipients(session: Session, audience: Audience) -> list[AppUser]:
    """Active users matching the filters, by name."""
    users = session.exec(
        select(AppUser).where(AppUser.is_active.is_(True)).order_by(AppUser.real_name)
    ).all()
    info, _plans = users_svc.subscription_info(session, [u.id for u in users])
    tagged = labels.by_user(session, [u.id for u in users]) if audience.labels else {}

    def matches(u: AppUser) -> bool:
        sub = info.get(u.id)
        return (
            (not audience.roles or u.role in audience.roles)
            and (not audience.states or user_state(u, sub) in audience.states)
            and (not audience.plans or (sub and sub["plan_id"]) in audience.plans)
            and (not audience.managers or (u.manager_id or 0) in audience.managers)
            and (not audience.labels
                 or any(lb.id in audience.labels for lb in tagged.get(u.id, ())))
        )

    return [u for u in users if matches(u)]


def channels(user: AppUser, push_ids: set[int]) -> list[NotificationChannel]:
    """Channels a broadcast reaches this user on, besides the in-app banner.
    push_ids: push.reachable(), read once for the whole list."""
    out = []
    if user.notify_via_telegram and user.telegram_id:
        out.append(NotificationChannel.telegram)
    if user.notify_via_email and user.effective_notify_email:
        out.append(NotificationChannel.email)
    if user.id in push_ids:
        out.append(NotificationChannel.push)
    return out


def broadcast(session: Session, message: str, *, subject: str | None = None,
              only_role: Role | None = None, audience: Audience | None = None,
              token: str | None = None) -> int:
    """Returns the messages sent. Raises IntegrityError if token was already used."""
    audience = audience or Audience(roles=[only_role] if only_role else [])
    users = recipients(session, audience)
    # Persisted independently of the push sends below: it backs the in-app
    # banner (base.html), which every matching user sees until dismissed,
    # regardless of whether their Telegram/email push succeeded.
    narrowed = not audience.is_everyone and audience.single_role is None
    record = Broadcast(
        message=message, subject=subject or None, only_role=audience.single_role, token=token,
        recipient_ids="," + "".join(f"{u.id}," for u in users) if narrowed else None,
    )
    session.add(record)
    # Committed before sending: a second submit of the same page must fail here,
    # and SQLite must not stay write-locked while the messages go out.
    session.commit()
    bid = record.id  # on every log row below (content preview)

    nonce = secrets.token_hex(6)
    sent = 0
    push_ids = push.reachable(session)
    # The broadcast is the biggest burst the app sends: one TLS handshake per
    # recipient is exactly the pattern a provider throttles. See bulk_session().
    with mail_service.bulk_session():
        for user in users:
            reach = channels(user, push_ids)
            if NotificationChannel.telegram in reach:
                if telegram_service.send_message(user.telegram_id, message):
                    sent += _log_result(session, user.id, NotificationChannel.telegram, nonce,
                                       broadcast_id=bid)
                else:
                    # Unreachable recipient (bot blocked, network, invalid token).
                    # Generic reason only: the Telegram error URL embeds the bot token.
                    _log_result(
                        session, user.id, NotificationChannel.telegram, nonce, broadcast_id=bid,
                        error=telegram_service.TELEGRAM_REFUSED,
                    )
            if NotificationChannel.email in reach:
                try:
                    unsub = unsubscribe.url_for(user)
                    html, text = render_message(message, user.locale, unsubscribe_url=unsub or "")
                    ok = mail_service.send_email(
                        user.effective_notify_email, subject_for(subject, user.locale),
                        text, html,
                        unsubscribe_url=unsub or None,
                    )
                except Exception as exc:  # noqa: BLE001
                    # One bad recipient must not abort the whole broadcast.
                    log.warning("broadcast email failed (user=%s): %s", user.id, exc)
                    _log_result(
                        session, user.id, NotificationChannel.email, nonce, broadcast_id=bid,
                        error=f"{type(exc).__name__}: {exc}"[:250],
                    )
                else:
                    if ok:
                        sent += _log_result(session, user.id, NotificationChannel.email, nonce,
                                       broadcast_id=bid)
            if NotificationChannel.push in reach:
                try:
                    ok = push.send_to_user(session, user.id, push_texts.payload(
                        "broadcast", user.locale, {"message": message, "subject": subject}))
                except Exception as exc:  # noqa: BLE001 - same as above
                    log.warning("broadcast push failed (user=%s): %s", user.id, exc)
                    _log_result(
                        session, user.id, NotificationChannel.push, nonce, broadcast_id=bid,
                        error=f"{type(exc).__name__}: {exc}"[:250],
                    )
                else:
                    if ok:
                        sent += _log_result(session, user.id, NotificationChannel.push, nonce,
                                            broadcast_id=bid)
            session.commit()
    return sent

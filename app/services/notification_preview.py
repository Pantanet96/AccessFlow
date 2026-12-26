"""Content preview for the sent-notifications history.

Message bodies are never stored: the preview rebuilds the context from the log
row plus the data as it is today, and renders it with the CURRENT templates. So
it shows what kind of message went out, not a byte-exact copy of it.

Nothing "live" leaks into a preview: the unsubscribe link and the welcome's
Telegram link (it carries an account-binding token) are replaced by "#".
"""
import html as _html
import json
import re
from dataclasses import dataclass
from datetime import date

from sqlmodel import Session, select

from app import runtime_config
from app.config import get_settings
from app.models import (
    AppUser,
    AuditLog,
    Broadcast,
    Invite,
    NotificationLog,
    NotificationType,
    Plan,
    Renewal,
    Subscription,
    local_date,
)
from app.services import broadcast as broadcast_service
from app.services import notifications, push_texts
from app.services.notification_templates import render_email, render_message, render_telegram

_PLACEHOLDER = "#"

# exp|ovd:<sub>:<step|"manual">:[<stamp>:]<YYYY-MM-DD>:user:<channel>
_EXPIRY_KEY_RE = re.compile(r"^(?:exp|ovd):\d+:[^:]+:(?:[0-9a-f]+:)?(\d{4}-\d{2}-\d{2}):")


@dataclass
class Preview:
    available: bool
    channel: str            # "email" | "telegram" | "push"
    subject: str = ""
    html: str = ""          # full email HTML (goes into an iframe srcdoc)
    text: str = ""          # plain-text email body when there is no HTML
    telegram_html: str = ""  # Telegram text, already converted to safe HTML
    title: str = ""         # push title (its body is in text)


def build_preview(session: Session, log: NotificationLog) -> Preview:
    channel = log.channel.value
    builder = _BUILDERS.get(_kind(log.type.value))
    result = builder(session, log) if builder else None
    if result is None:
        return Preview(available=False, channel=channel)
    if result.html or result.text or result.telegram_html:
        return result
    return Preview(available=False, channel=channel)  # template blanked out


def _kind(type_value: str) -> str:
    # Legacy day-specific members ("expiry_7d", "overdue_1d") -> generic ones.
    if type_value.startswith("expiry_"):
        return "expiry_reminder"
    if type_value.startswith("overdue_"):
        return "overdue_reminder"
    return type_value


def _push(type_: str, locale: str, ctx: dict) -> Preview:
    p = push_texts.payload(type_, locale, ctx)
    return Preview(True, "push", title=p["title"], text=p["body"])


def _render(session: Session, log: NotificationLog, type_: str, locale: str,
            ctx: dict) -> Preview:
    channel = log.channel.value
    if channel == "push":
        return _push(type_, locale, ctx)
    if channel == "telegram":
        return Preview(True, channel,
                       telegram_html=telegram_to_html(render_telegram(session, type_, locale, ctx)))
    subject, html, text = render_email(session, type_, locale, ctx,
                                       unsubscribe_url=_PLACEHOLDER)
    return Preview(True, channel, subject=subject, html=html,
                   text="" if html else text)


def _expiry(session: Session, log: NotificationLog) -> Preview | None:
    user = session.get(AppUser, log.user_id) if log.user_id else None
    sub = session.get(Subscription, log.subscription_id) if log.subscription_id else None
    plan = session.get(Plan, sub.plan_id) if sub else None
    if user is None or sub is None or plan is None:
        return None
    m = _EXPIRY_KEY_RE.match(log.dedup_key)
    if m:
        exp = m.group(1)
    elif sub.expiry_at is not None:
        exp = local_date(sub.expiry_at).isoformat()  # "fail:" rows carry no date
    else:
        return None
    days = (date.fromisoformat(exp) - local_date(log.sent_at)).days
    return _render(session, log, notifications._expiry_type(plan, days), user.locale,
                   notifications._expiry_ctx(session, user, plan, exp, days))


def _time(session: Session, log: NotificationLog) -> Preview | None:
    """With what was left then, which is in the key ("fail:" rows don't say)."""
    user = session.get(AppUser, log.user_id) if log.user_id else None
    sub = session.get(Subscription, log.subscription_id) if log.subscription_id else None
    plan = session.get(Plan, sub.plan_id) if sub else None
    parts = log.dedup_key.split(":")
    if user is None or plan is None or not plan.metering or parts[0] != "time":
        return None
    then = Subscription(**{**sub.model_dump(), "balance": int(parts[2])})  # a copy, never saved
    return _render(session, log,
                   "user_time_over" if log.type == NotificationType.time_over else "user_time_low",
                   user.locale, notifications._time_ctx(session, user, plan, then))


def _gift(session: Session, log: NotificationLog) -> Preview | None:
    user = session.get(AppUser, log.user_id) if log.user_id else None
    sub = session.get(Subscription, log.subscription_id) if log.subscription_id else None
    plan = session.get(Plan, sub.plan_id) if sub else None
    detail = notifications.gift_detail(session, user.id, log.sent_at) if user else None
    if plan is None or detail is None:
        return None
    return _render(session, log, "user_gift", user.locale,
                   notifications._gift_ctx(session, user, plan, sub, detail))


def _welcome(session: Session, log: NotificationLog) -> Preview | None:
    user = session.get(AppUser, log.user_id) if log.user_id else None
    sub = session.get(Subscription, log.subscription_id) if log.subscription_id else None
    plan = session.get(Plan, sub.plan_id) if sub else None
    if user is None or sub is None or plan is None:
        return None
    ctx = notifications._welcome_ctx(session, user, plan, sub)
    if ctx.get("telegram_link"):
        ctx["telegram_link"] = _PLACEHOLDER  # carries an account-binding token
    return _render(session, log, "welcome", user.locale, ctx)


def _digest(session: Session, log: NotificationLog) -> Preview | None:
    mgr = session.get(AppUser, log.user_id) if log.user_id else None
    if mgr is None:
        return None
    lookahead = runtime_config.digest_lookahead()
    items = notifications.collectables(session, manager_id=notifications.digest_scope(mgr),
                                       lookahead=lookahead, today=log.sent_at)
    ctx = {
        "name": mgr.real_name,
        "items": items,
        "count": len(items),
        "window_days": lookahead,
        "total_eur": f"{sum(r['amount_cents'] for r in items) / 100:.2f}",
    }
    return _render(session, log, "manager_digest", mgr.locale, ctx)


def _trial_removal(session: Session, log: NotificationLog) -> Preview | None:
    rcpt = session.get(AppUser, log.user_id) if log.user_id else None
    sub = session.get(Subscription, log.subscription_id) if log.subscription_id else None
    if rcpt is None or sub is None or sub.expiry_at is None:
        return None
    user = session.get(AppUser, sub.user_id)
    plan = session.get(Plan, sub.plan_id)
    if user is None or plan is None:
        return None
    row = {
        "user": user, "sub": sub, "plan": plan,
        "days_over": (local_date(log.sent_at) - local_date(sub.expiry_at)).days,
    }
    return _render(session, log, "manager_trial_removal", rcpt.locale,
                   notifications._trial_removal_ctx(rcpt, row))


def _library(session: Session, log: NotificationLog) -> Preview | None:
    """The libraries come from the activity log: once ended, they are gone from
    their table."""
    user = session.get(AppUser, log.user_id) if log.user_id else None
    parts = log.dedup_key.split(":")
    if user is None or parts[0] not in ("libend", "libgiven"):
        return None  # "fail:" rows don't say which day
    given_now = parts[0] == "libgiven"
    until, titles = parts[2], []
    for raw in session.exec(
        select(AuditLog.detail).where(AuditLog.action == "temp_libraries")
        .where(AuditLog.target_id == str(user.id)).where(AuditLog.created_at <= log.sent_at)
        .order_by(AuditLog.id)
    ).all():
        given = json.loads(raw)
        # The last date given for each library is the one that counted.
        titles = [t for t in titles if t not in given["titles"]]
        if given["until"] == until:
            titles = given["titles"] if given_now else titles + given["titles"]
    if not titles:
        return None
    days = (date.fromisoformat(until) - local_date(log.sent_at)).days
    return _render(session, log, "user_library_given" if given_now else "user_library_end",
                   user.locale, notifications._library_ctx(user, titles, until, days))


def _renewal(session: Session, log: NotificationLog) -> Preview | None:
    """The request (or payment) the message was about: the latest one of that
    subscription up to the send. None if the request was cancelled since."""
    rcpt = session.get(AppUser, log.user_id) if log.user_id else None
    sub = session.get(Subscription, log.subscription_id) if log.subscription_id else None
    user = session.get(AppUser, sub.user_id) if sub else None
    if rcpt is None or user is None:
        return None
    topup = log.type == NotificationType.topup_paid
    paid = topup or log.type == NotificationType.renewal_paid
    when = Renewal.paid_at if paid else Renewal.created_at
    renewal = session.exec(
        select(Renewal).where(Renewal.subscription_id == sub.id)
        .where(when <= log.sent_at).order_by(when.desc())
    ).first()
    plan = session.get(Plan, renewal.plan_id) if renewal else None
    if plan is None:
        return None
    return _render(session, log, "user_topup_paid" if topup else "user_renewal_paid" if paid else "manager_renewal_request",
                   rcpt.locale, notifications._renewal_ctx(rcpt, user, plan, sub, renewal))


def _invite(session: Session, log: NotificationLog) -> Preview | None:
    inv = session.get(Invite, log.invite_id) if log.invite_id else None
    if inv is None:
        return None
    return _render(session, log, "invite", get_settings().default_locale,
                   notifications._invite_ctx(session, inv))


def _broadcast(session: Session, log: NotificationLog) -> Preview | None:
    if log.broadcast_id is not None:
        b = session.get(Broadcast, log.broadcast_id)
    else:
        # Rows from before broadcast_id: the latest broadcast created up to the
        # send (the row is written right after its Broadcast, within seconds).
        b = session.exec(
            select(Broadcast)
            .where(Broadcast.created_at <= log.sent_at)
            .order_by(Broadcast.created_at.desc())
        ).first()
        if b is not None and (log.sent_at - b.created_at).total_seconds() > 3600:
            b = None  # too far apart to be the same broadcast
    if b is None:
        return None
    channel = log.channel.value
    if channel == "telegram":
        # Broadcasts go to Telegram as plain text (no parse_mode).
        return Preview(True, channel, telegram_html=_html.escape(b.message, quote=False))
    user = session.get(AppUser, log.user_id) if log.user_id else None
    if channel == "push":
        return _push("broadcast", user.locale if user else "", {"message": b.message, "subject": b.subject})
    subject = broadcast_service.subject_for(b.subject, user.locale if user else "")
    html, _text = render_message(b.message, user.locale if user else "it",
                                 unsubscribe_url=_PLACEHOLDER)
    return Preview(True, channel, subject=subject, html=html)


def _job_problem(session: Session, log: NotificationLog) -> Preview | None:
    user = session.get(AppUser, log.user_id) if log.user_id else None
    type_, _sep, rest = log.dedup_key.partition(":")
    if user is None or not type_.startswith("job_"):
        return None  # "fail:" rows don't say which job
    return _push(type_, user.locale,
                 notifications._job_problem_ctx(rest.split(":")[0], user.locale))


_BUILDERS = {
    "job_problem": _job_problem,
    "expiry_reminder": _expiry,
    "overdue_reminder": _expiry,
    "welcome": _welcome,
    "manager_digest": _digest,
    "trial_removal": _trial_removal,
    "library_given": _library,
    "library_end": _library,
    "renewal_request": _renewal,
    "renewal_paid": _renewal,
    "topup_paid": _renewal,
    "gift": _gift,
    "time_low": _time,
    "time_over": _time,
    "invite": _invite,
    "broadcast": _broadcast,
}


# ---- Telegram MarkdownV2 -> HTML (display only) -------------------------------

_MD_TAGS = {"*": "b", "_": "i", "~": "s", "`": "code"}
_LINK_RE = re.compile(r"\[((?:\\.|[^\]\\])*)\]\(((?:\\.|[^)\\])*)\)")


def _unescape(s: str) -> str:
    return re.sub(r"\\(.)", r"\1", s)


def telegram_to_html(md: str) -> str:
    """Readable HTML from a MarkdownV2 message: drops escapes, maps *bold*,
    _italic_, ~strike~, `code`, [text](url). Everything else is escaped."""
    out: list[str] = []
    open_tags: list[str] = []
    i = 0
    while i < len(md):
        ch = md[i]
        if ch == "\\" and i + 1 < len(md):
            out.append(_html.escape(md[i + 1], quote=False))
            i += 2
            continue
        if ch == "[":
            m = _LINK_RE.match(md, i)
            if m:
                url = _unescape(m.group(2))
                safe = url if url.startswith(("http://", "https://", "tg://")) else _PLACEHOLDER
                out.append('<a href="%s">%s</a>' % (
                    _html.escape(safe), telegram_to_html(m.group(1))))
                i = m.end()
                continue
        if ch in _MD_TAGS:
            tag = _MD_TAGS[ch]
            if open_tags and open_tags[-1] == tag:
                open_tags.pop()
                out.append(f"</{tag}>")
            else:
                open_tags.append(tag)
                out.append(f"<{tag}>")
            i += 1
            continue
        out.append(_html.escape(ch, quote=False))
        i += 1
    out.extend(f"</{t}>" for t in reversed(open_tags))  # unbalanced input
    return "".join(out)

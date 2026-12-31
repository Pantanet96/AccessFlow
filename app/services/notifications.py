"""Expiry-reminder engine: build context, render per-channel templates, send, dedup, scan.

Message COPY lives in app/services/notification_templates.py (channel-split,
per-locale, admin-overridable). This module only builds the context dict, picks
the template type, renders per channel, and handles dedup + the daily scan.
"""
import json
import logging
import uuid
from datetime import date, datetime, timedelta

from sqlalchemy import delete, or_
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from app import branding, runtime_config
from app.config import get_settings
from app.i18n import N_, translate
from app.models import (
    AppUser,
    AuditLog,
    NotificationChannel,
    NotificationLog,
    NotificationType,
    Plan,
    Renewal,
    Role,
    Subscription,
    SubscriptionStatus,
    local_date,
    utcnow,
)
from app.services import (
    job_runs,
    mail_service,
    meter,
    push,
    push_texts,
    telegram_service,
    unsubscribe,
)
from app.services.notification_templates import _fmt_money, render_email, render_telegram

_TG = "MarkdownV2"  # templates emit MarkdownV2; dynamic values escaped via |tg
log = logging.getLogger("pum.notifications")


def _ntype_for(days: int) -> NotificationType:
    """Generic, day-agnostic category. The exact day is preserved in the
    dedup_key, so the enum only marks pre-expiry vs overdue."""
    return (
        NotificationType.overdue_reminder if days <= 0
        else NotificationType.expiry_reminder
    )


def _amount_eur(plan: Plan) -> str:
    return f"{plan.price_cents / 100:.2f}"


def _log_failure(
    session: Session,
    recipient_id: int | None,
    sub_id: int | None,
    ntype: NotificationType,
    channel: NotificationChannel,
    error: str,
    invite_id: int | None = None,
) -> None:
    """Record a failed send for the history view. Uses a synthetic dedup_key so it
    never collides and never blocks the real send's retry on the next run."""
    session.add(
        NotificationLog(
            user_id=recipient_id,
            invite_id=invite_id,
            subscription_id=sub_id,
            type=ntype,
            channel=channel,
            dedup_key=f"fail:{uuid.uuid4().hex}",
            status="failed",
            error=error[:250],
        )
    )
    session.commit()
    recipient = session.get(AppUser, recipient_id) if recipient_id else None
    job_runs.report("send_failed", recipient.real_name if recipient else "")


def _send_deduped(
    session: Session,
    *,
    recipient_id: int | None,
    sub_id: int | None,
    ntype: NotificationType,
    channel: NotificationChannel,
    dedup_key: str,
    sender,
    invite_id: int | None = None,
) -> bool:
    existing = session.exec(
        select(NotificationLog).where(NotificationLog.dedup_key == dedup_key)
    ).first()
    if existing is not None:
        return False
    try:
        sent = sender()
    except Exception as exc:  # noqa: BLE001 - one bad recipient must not abort the scan
        # Real runtime failure (only email raises: SMTP down, no network, timeout,
        # auth). The SMTP exception text is safe (no secrets). Log it for the
        # history view and treat as not-sent so the next run retries.
        log.warning("notification send failed (recipient=%s, key=%s): %s",
                    recipient_id, dedup_key, exc)
        _log_failure(session, recipient_id, sub_id, ntype, channel,
                     f"{type(exc).__name__}: {exc}", invite_id=invite_id)
        return False
    if not sent:
        # Telegram never raises; it returns False on any failure (bot blocked,
        # network, invalid token). Record it WITHOUT the raw reason: the Telegram
        # error URL embeds the bot token and must never be persisted/logged.
        # Email returning False means SMTP is simply unconfigured (a choice, not a
        # fault) -> no failure row.
        if channel == NotificationChannel.telegram:
            _log_failure(session, recipient_id, sub_id, ntype, channel,
                         telegram_service.TELEGRAM_REFUSED,
                         invite_id=invite_id)
        return False  # retry next run
    session.add(
        NotificationLog(
            user_id=recipient_id,
            invite_id=invite_id,
            subscription_id=sub_id,
            type=ntype,
            channel=channel,
            dedup_key=dedup_key,
        )
    )
    try:
        session.commit()
    except IntegrityError:
        # Another run logged the same key between our check and now (unique
        # dedup_key): it went out twice at worst, but must not abort the scan.
        session.rollback()
        return False
    return True


def _send_email(session, *, recipient, sub_id, ntype, dedup_key, type_, ctx) -> bool:
    if not (recipient.notify_via_email and recipient.effective_notify_email):
        return False
    # One link, used twice: as the List-Unsubscribe header the mailbox
    # provider turns into its own button, and as a visible line in the
    # footer for the clients that show no such button.
    unsub = unsubscribe.url_for(recipient)
    subject, html, text = render_email(session, type_, recipient.locale, ctx,
                                       unsubscribe_url=unsub)
    if not (subject or html or text):
        return False  # template empty for this type/locale -> nothing to send
    return _send_deduped(
        session,
        recipient_id=recipient.id,
        sub_id=sub_id,
        ntype=ntype,
        channel=NotificationChannel.email,
        dedup_key=dedup_key,
        sender=lambda: mail_service.send_email(
            recipient.effective_notify_email, subject, text, html=html or None,
            unsubscribe_url=unsub or None,
        ),
    )


def _send_telegram(session, *, recipient, sub_id, ntype, dedup_key, type_, ctx) -> bool:
    if not (recipient.notify_via_telegram and recipient.telegram_id):
        return False
    body = render_telegram(session, type_, recipient.locale, ctx)
    if not body:
        return False
    return _send_deduped(
        session,
        recipient_id=recipient.id,
        sub_id=sub_id,
        ntype=ntype,
        channel=NotificationChannel.telegram,
        dedup_key=dedup_key,
        sender=lambda: telegram_service.send_message(recipient.telegram_id, body, parse_mode=_TG),
    )


def _send_push(session, *, recipient, sub_id, ntype, dedup_key, type_, ctx) -> bool:
    """On every device the recipient turned on; one log row for all of them."""
    return _send_deduped(
        session,
        recipient_id=recipient.id,
        sub_id=sub_id,
        ntype=ntype,
        channel=NotificationChannel.push,
        dedup_key=dedup_key,
        sender=lambda: push.send_to_user(
            session, recipient.id, push_texts.payload(type_, recipient.locale, ctx)),
    )


_CHANNELS = (("email", _send_email), ("telegram", _send_telegram), ("push", _send_push))


def _expiry_type(plan: Plan, days: int) -> str:
    kind = "user_trial" if plan.is_trial else "user"
    return f"{kind}_overdue" if days <= 0 else f"{kind}_expiry"


def _duration(plan: Plan, locale: str) -> str:
    if plan.metering == "hours":
        return translate(N_("%(h)d h"), locale) % {"h": plan.hours}
    if plan.metering == "credit":
        return translate(N_("%(price)s per hour"), locale) % {
            "price": _fmt_money(f"{plan.rate_cents / 100:.2f}", locale)}
    parts = []
    for n, one, many in ((plan.duration_months, N_("1 month"), N_("%(n)d months")),
                         (plan.duration_days, N_("1 day"), N_("%(n)d days"))):
        if n:
            parts.append(translate(one if n == 1 else many, locale) % {"n": n})
    return " + ".join(parts)


def _offers(session: Session, locale: str) -> list[dict]:
    """The plans to go on with after a trial: only the ones chosen for it."""
    out = []
    for p in session.exec(
        select(Plan).where(Plan.offer_after_trial.is_(True)).where(Plan.active.is_(True))
        .where(Plan.is_paid.is_(True)).order_by(Plan.price_cents)
    ).all():
        duration = _duration(p, locale)
        out.append({
            # A plan called "1 month" does not need its duration again.
            "name": p.name if duration.lower() in p.name.lower() else f"{p.name} ({duration})",
            "amount_eur": _amount_eur(p),
        })
    return out


def _active_manager(session: Session, user: AppUser) -> AppUser | None:
    """Never the user themselves: staff can have a subscription too."""
    mgr = session.get(AppUser, user.manager_id) if user.manager_id else None
    if mgr is not None and mgr.is_active and mgr.role != Role.user and mgr.id != user.id:
        return mgr
    return None


def _contact(session: Session, user: AppUser) -> AppUser | None:
    """Who a message tells the user to write to."""
    return _active_manager(session, user) or session.exec(
        select(AppUser).where(AppUser.role == Role.superadmin)
        .where(AppUser.is_active.is_(True)).order_by(AppUser.id)
    ).first()


def contact_name(session: Session, user: AppUser) -> str:
    contact = _contact(session, user)
    return contact.real_name if contact else branding.app_name()


def server_name() -> str:
    """The Plex server as the user sees it in their app."""
    return runtime_config.plex_config()["server_name"] or "Plex"


def _expiry_ctx(session: Session, user: AppUser, plan: Plan, exp: str, days: int) -> dict:
    """Context shared by the expiry messages of plans and trials (send + content
    preview)."""
    # Days of access left, today included: reconcile_all suspends the day after
    # the last one. Never 0 in a message that doesn't say "suspended".
    # Hours and credit have no grace.
    grace_left = 0 if plan.metering else user.grace_days + days + 1  # days <= 0 when overdue
    return {
        **({"offers": _offers(session, user.locale)} if plan.is_trial else {}),
        "name": user.real_name,
        "plan_name": plan.name,
        "expiry_date": exp,
        "days": days,
        "grace_left": grace_left,
        "suspended": days <= 0 and grace_left <= 0,
        "contact_name": contact_name(session, user),
    }


# ---- Hours and credit: running low, finished ----

def _time_ctx(session: Session, user: AppUser, plan: Plan, sub: Subscription) -> dict:
    """Context of user_time_low / user_time_over (send + content preview)."""
    return {
        **({"offers": _offers(session, user.locale)} if plan.is_trial else {}),
        "name": user.real_name,
        "plan_name": plan.name,
        "left": meter.left_text(plan, sub, user.locale) if meter.counted(plan, sub) else "",
        # For the push: no amounts on a locked screen.
        "time_left": meter.hours_text(
            meter.seconds_left(plan, sub) if meter.counted(plan, sub) else 0, user.locale),
        "credit": plan.metering == "credit",
        "expiry_date": local_date(sub.expiry_at).isoformat() if sub.expiry_at else "",
        "contact_name": contact_name(session, user),
        "server_name": server_name(),
    }


def notify_time(session: Session, sub: Subscription, *, over: bool) -> int:
    """What is left of the hours or credit. The caller decides when: here nothing
    is a duplicate. The amount is in the key for the content preview."""
    user, plan = session.get(AppUser, sub.user_id), session.get(Plan, sub.plan_id)
    if user is None or plan is None:
        return 0
    ctx = _time_ctx(session, user, plan, sub)
    key = f"time:{sub.id}:{sub.balance or 0}:{uuid.uuid4().hex}"
    return sum(
        send(session, recipient=user, sub_id=sub.id,
             ntype=NotificationType.time_over if over else NotificationType.time_low,
             type_="user_time_over" if over else "user_time_low",
             dedup_key=f"{key}:{channel}", ctx=ctx)
        for channel, send in _CHANNELS)


def _gift_ctx(session: Session, user: AppUser, plan: Plan, sub: Subscription, detail: dict) -> dict:
    """Context of user_gift. `detail` is what the activity log keeps of it: the
    preview has nothing else."""
    from app.services import gifts

    then = Subscription(**{**sub.model_dump(), "balance": detail.get("balance")})  # a copy, never saved
    return {
        "name": user.real_name,
        "plan_name": plan.name,
        "gift": gifts.text(gifts.Gift(
            *(detail.get(k, 0) for k in ("days", "hours", "credit_cents"))), user.locale),
        "reason": detail.get("reason", ""),
        "left": meter.left_text(plan, then, user.locale) if meter.counted(plan, then) else "",
        "expiry_date": detail.get("until", ""),
    }


def gift_detail(session: Session, user_id: int, before: datetime | None = None) -> dict | None:
    """The person's last gift, up to `before`."""
    stmt = select(AuditLog.detail).where(AuditLog.action == "gift").where(
        AuditLog.target_id == str(user_id))
    if before is not None:
        stmt = stmt.where(AuditLog.created_at <= before)
    raw = session.exec(stmt.order_by(AuditLog.id.desc())).first()
    return json.loads(raw) if raw else None


def send_gift_notices(sub_ids: list[int]) -> None:
    """Background task: tell them what they were just given. Own session, one
    connection to the mail server for everybody."""
    from app.db import engine

    with Session(engine) as session, mail_service.bulk_session():
        for sub_id in sub_ids:
            try:
                sub = session.get(Subscription, sub_id)
                user, plan = session.get(AppUser, sub.user_id), session.get(Plan, sub.plan_id)
                detail = gift_detail(session, user.id)
                if detail is None or not user.is_active:
                    continue
                ctx, key = _gift_ctx(session, user, plan, sub, detail), uuid.uuid4().hex
                for channel, send in _CHANNELS:
                    send(session, recipient=user, sub_id=sub.id, ntype=NotificationType.gift,
                         type_="user_gift", dedup_key=f"gift:{sub.id}:{key}:{channel}", ctx=ctx)
            except Exception:  # noqa: BLE001 - the others still have to know
                session.rollback()
                log.exception("gift notice failed (subscription=%s)", sub_id)


def notify_expiry(
    session: Session, sub: Subscription, days: int, bucket: int | None = None
) -> None:
    """Remind the user `days` from expiry. `bucket` is the reminder-ladder step
    this send stands for (dedup key); it differs from `days` on a catch-up."""
    step = days if bucket is None else bucket
    user = session.get(AppUser, sub.user_id)
    plan = session.get(Plan, sub.plan_id)
    if user is None or plan is None or sub.expiry_at is None:
        return
    overdue = days <= 0
    ntype = _ntype_for(days)
    exp = local_date(sub.expiry_at).isoformat()
    tag = "ovd" if overdue else "exp"      # dedup namespace per phase

    user_type = _expiry_type(plan, days)
    uctx = _expiry_ctx(session, user, plan, exp, days)
    _send_email(
        session, recipient=user, sub_id=sub.id, ntype=ntype, type_=user_type,
        dedup_key=f"{tag}:{sub.id}:{step}:{exp}:user:email", ctx=uctx,
    )
    _send_telegram(
        session, recipient=user, sub_id=sub.id, ntype=ntype, type_=user_type,
        dedup_key=f"{tag}:{sub.id}:{step}:{exp}:user:telegram", ctx=uctx,
    )
    _send_push(
        session, recipient=user, sub_id=sub.id, ntype=ntype, type_=user_type,
        dedup_key=f"{tag}:{sub.id}:{step}:{exp}:user:push", ctx=uctx,
    )
    # NB: managers are NOT pinged per-user here anymore — that spammed them once
    # per user per reminder day. They get a consolidated weekly digest instead
    # (run_manager_digests below).


CATCH_UP_DAYS = 7
UNASSIGNED = 0  # collectables: users without a manager (same as in reports)


def run_expiry_scan(session: Session, today: datetime | None = None) -> dict:
    now = today or utcnow()
    counts = {"notified": 0, "expired": 0}
    sched = runtime_config.reminder_schedule()
    fire_days = set(sched["before"]) | set(sched["after"])
    subs = session.exec(
        select(Subscription).where(
            Subscription.status.in_(
                (SubscriptionStatus.active, SubscriptionStatus.expired)
            )
        )
    ).all()
    # One SMTP connection for the whole scan instead of one per message: see
    # mail_service.bulk_session(). Opened lazily, so a scan that sends nothing
    # (or an instance with no SMTP) never touches the network.
    with mail_service.bulk_session():
        for sub in subs:
            if sub.expiry_at is None:          # unlimited / F&F -> never dunned
                continue
            days_left = (local_date(sub.expiry_at) - local_date(now)).days
            user = session.get(AppUser, sub.user_id)
            # They said they won't renew, or are off the server: nothing to ask.
            gone = sub.wont_renew or (user is not None and user.plex_removed_at is not None)
            # Latest step already reached, not only an exact hit: an exact match
            # lost a reminder for good when its send failed (SMTP down) or the app
            # was off that day. The per-step dedup key keeps each one once-only.
            # ponytail: catch-up capped at CATCH_UP_DAYS and kept within the phase
            # (before/after expiry), so an old overdue sub isn't dunned on deploy.
            # Hours or credit finished: said when it happened.
            told = sub.balance_step == meter.OVER and meter.used_up(session.get(Plan, sub.plan_id), sub)
            reached = [
                b for b in fire_days
                if days_left <= b <= days_left + CATCH_UP_DAYS and (b > 0) == (days_left > 0)
                and not (told and b == 0)
            ]
            if reached and not gone:
                notify_expiry(session, sub, days_left, bucket=min(reached))
                counts["notified"] += 1
            # Flip to expired once; expired subs stay scanned so overdue buckets fire.
            if days_left < 0 and sub.status != SubscriptionStatus.expired:
                sub.status = SubscriptionStatus.expired
                session.add(sub)
                session.commit()
                counts["expired"] += 1
    return counts


# ---- Manager weekly "collect" digest (cumulative, anti-spam) ----

def collectables(session, *, manager_id=None, lookahead, today=None):
    """Rows of paid subs expiring within `lookahead` days (overdue included) with
    NO pending renewal yet, but not of who won't renew, is off the server or is
    listed to be removed from it.
    manager_id=None -> everybody (admins' Collect page); UNASSIGNED -> users
    without a manager, who are the superadmin's own; any other -> that manager's
    users (digest + moderator page). Most overdue first."""
    from app.services import removals
    from app.services.subscriptions import get_current_subscription, has_pending_renewal

    now = today or utcnow()
    today = local_date(now)
    stmt = select(AppUser).where(AppUser.is_active.is_(True))
    if manager_id == UNASSIGNED:
        stmt = stmt.where(AppUser.manager_id.is_(None))
    elif manager_id is not None:
        stmt = stmt.where(AppUser.manager_id == manager_id)
    users = session.exec(stmt).all()
    leaving = {r["user"].id for r in removals.due(session, users, today=now)}
    rows = []
    for u in users:
        if u.id in leaving:
            continue
        # active OR expired: overdue subs are flipped to `expired` by the daily
        # scan; they are the MOST important to collect, so must not be dropped.
        sub = get_current_subscription(session, u.id)
        if sub is None or sub.expiry_at is None:
            continue
        if sub.wont_renew or u.plex_removed_at is not None:
            continue
        plan = session.get(Plan, sub.plan_id)
        if plan is None or not plan.is_paid:
            continue
        days_left = (local_date(sub.expiry_at) - today).days
        if days_left > lookahead:
            continue
        if has_pending_renewal(session, sub.id):
            continue
        rows.append({
            "user_id": u.id,
            "sub_id": sub.id,
            "user_name": u.real_name,
            "plan_name": plan.name,
            "expiry_date": local_date(sub.expiry_at).isoformat(),
            "days_left": days_left,
            "over": sub.status == SubscriptionStatus.expired,  # hours end during the day
            "amount_cents": plan.price_cents,
            "amount_eur": _amount_eur(plan),
        })
    rows.sort(key=lambda r: r["days_left"])
    return rows


def digest_scope(user: AppUser) -> int:
    """Whose users `user`'s digest is about (collectables' manager_id)."""
    return UNASSIGNED if user.role == Role.superadmin else user.id


def run_manager_digests(session, today=None) -> int:
    """Weekly per-manager collect digest; the superadmin's is about the users
    without a manager. For each one with digest_enabled and
    digest_weekday == today's weekday, send ONE email/Telegram listing their
    collectable subs within the lookahead window. Idempotent per ISO week.
    Channels reuse the manager's notify_via_email / notify_via_telegram prefs."""
    now = today or utcnow()
    local_today = local_date(now)
    weekday = local_today.weekday()
    lookahead = runtime_config.digest_lookahead()
    period = local_today.strftime("%G-W%V")
    mgr_ids = {
        u.manager_id for u in session.exec(
            select(AppUser).where(AppUser.manager_id.is_not(None))
        ).all()
    } | set(session.exec(select(AppUser.id).where(AppUser.role == Role.superadmin)).all())
    sent = 0
    with mail_service.bulk_session():
        for mid in mgr_ids:
            mgr = session.get(AppUser, mid)
            if mgr is None or not mgr.is_active or not mgr.digest_enabled:
                continue
            if mgr.digest_weekday != weekday:
                continue
            items = collectables(session, manager_id=digest_scope(mgr), lookahead=lookahead,
                                 today=now)
            if not items:
                continue
            total_cents = sum(r["amount_cents"] for r in items)
            ctx = {
                "name": mgr.real_name,
                "items": items,
                "count": len(items),
                "window_days": lookahead,
                "total_eur": f"{total_cents / 100:.2f}",
            }
            sent += _send_email(
                session, recipient=mgr, sub_id=None,
                ntype=NotificationType.manager_digest, type_="manager_digest",
                dedup_key=f"digest:{mid}:{period}:email", ctx=ctx,
            )
            sent += _send_telegram(
                session, recipient=mgr, sub_id=None,
                ntype=NotificationType.manager_digest, type_="manager_digest",
                dedup_key=f"digest:{mid}:{period}:telegram", ctx=ctx,
            )
            sent += _send_push(
                session, recipient=mgr, sub_id=None,
                ntype=NotificationType.manager_digest, type_="manager_digest",
                dedup_key=f"digest:{mid}:{period}:push", ctx=ctx,
            )
    return sent


# ---- Trial or plan over, still on the server: ask staff to remove the user ----

def _trial_removal_ctx(recipient: AppUser, row: dict) -> dict:
    """Context for manager_trial_removal (send + content preview)."""
    return {
        "name": recipient.real_name,
        "user_name": row["user"].real_name,
        "user_id": row["user"].id,
        "plan_name": row["plan"].name,
        "expiry_date": local_date(row["sub"].expiry_at).isoformat(),
        "days": row["days_over"],
    }


def _trial_removal_recipients(session: Session, user: AppUser) -> list[AppUser]:
    """The user's manager plus every admin/superadmin (only they can remove from
    Plex; the manager is told because the user is theirs)."""
    staff = session.exec(
        select(AppUser)
        .where(AppUser.is_active.is_(True))
        .where(AppUser.role.in_((Role.admin, Role.superadmin)))
    ).all()
    out = {u.id: u for u in staff}
    if user.manager_id and user.manager_id not in out:
        mgr = session.get(AppUser, user.manager_id)
        if mgr is not None and mgr.is_active and mgr.role != Role.user:
            out[mgr.id] = mgr
    return list(out.values())


def run_removal_reminders(session: Session, today: datetime | None = None) -> int:
    """Once per expiry (dedup on sub + its date): tell the manager and admins
    that the user is still on the Plex server. More time that runs out again is
    a new expiry, so it is reminded again."""
    from app.services.removals import REMOVAL_AFTER_DAYS, all_due

    sent = 0
    with mail_service.bulk_session():
        for row in all_due(session, today=today):
            sub = row["sub"]
            if (not row["plan"].is_trial
                    and row["days_over"] > REMOVAL_AFTER_DAYS + CATCH_UP_DAYS):
                continue  # long gone: listed on the home page, no flood of messages
            exp = local_date(sub.expiry_at).isoformat()
            for rcpt in _trial_removal_recipients(session, row["user"]):
                ctx = _trial_removal_ctx(rcpt, row)
                for channel, send in _CHANNELS:
                    sent += send(
                        session, recipient=rcpt, sub_id=sub.id,
                        ntype=NotificationType.trial_removal,
                        type_="manager_trial_removal",
                        dedup_key=f"trialrm:{sub.id}:{exp}:{rcpt.id}:{channel}",
                        ctx=ctx,
                    )
    return sent


# ---- Temporary libraries: given (optional), about to end ----

def _library_ctx(user: AppUser, titles: list[str], until: str, days: int) -> dict:
    """Context for user_library_given / user_library_end (send + content preview)."""
    return {"name": user.real_name, "libraries": titles, "expiry_date": until, "days": days}


def send_library_given(user_id: int, titles: list[str], until: date) -> None:
    """Background task: whoever gave the libraries chose to tell the user."""
    from app.db import engine

    try:
        with Session(engine) as session, mail_service.bulk_session():
            user = session.get(AppUser, user_id)
            ctx = _library_ctx(user, titles, until.isoformat(),
                               (until - local_date(utcnow())).days)
            stamp = uuid.uuid4().hex  # their choice every time: never deduped
            for channel, send in _CHANNELS:
                send(session, recipient=user, sub_id=None,
                     ntype=NotificationType.library_given, type_="user_library_given",
                     dedup_key=f"libgiven:{user.id}:{until}:{stamp}:{channel}", ctx=ctx)
    except Exception:  # noqa: BLE001 - the libraries are already given
        log.exception("library notice failed (user=%s)", user_id)


def run_library_end_reminders(session: Session, today: datetime | None = None) -> int:
    """Once per person and end day. A later date is a new message, and so is
    another library ending the same day (its row has a higher id)."""
    from app.services import temp_access

    day, sent = local_date(today or utcnow()), 0
    with mail_service.bulk_session():
        for user, until, rows in temp_access.ending(session, day):
            ctx = _library_ctx(user, [r.title for r in rows], until.isoformat(),
                               (until - day).days)
            for channel, send in _CHANNELS:
                sent += send(
                    session, recipient=user, sub_id=None,
                    ntype=NotificationType.library_end, type_="user_library_end",
                    dedup_key=f"libend:{user.id}:{until}:{max(r.id for r in rows)}:{channel}",
                    ctx=ctx,
                )
    return sent


# ---- Invite email (no AppUser yet: the invitee signs up on Plex first) ----

def _invite_ctx(session: Session, invite) -> dict:
    """Invite email context (send + content preview)."""
    import json

    base = runtime_config.public_base_url()
    try:
        libraries = json.loads(invite.libraries) if invite.libraries else []
    except (ValueError, TypeError):
        libraries = []
    if not libraries:
        libraries = runtime_config.plex_default_sections()
    plan = session.get(Plan, invite.plan_id) if invite.plan_id else None
    inviter = session.get(AppUser, invite.created_by) if invite.created_by else None
    return {
        "name": invite.real_name,
        "email": invite.email,
        "login_url": f"{base}/login" if base else "",
        "libraries": libraries,
        "plan_name": plan.name if plan else "",
        "inviter_name": (inviter.real_name if inviter else "") or branding.app_name(),
        "expires_date": local_date(invite.expires_at).isoformat() if invite.expires_at else "",
    }


def notify_invite(session: Session, invite, *, resend: bool = False) -> bool:
    """Email an invitee the two ways in to the shared server. Returns True if the
    message went out.

    Not routed through `_send_email`: that needs an AppUser for the recipient's
    locale and channel preferences, and an invitee has neither yet. Locale is the
    instance default; the log row carries `invite_id` instead of `user_id`.
    `resend` gives the send its own dedup key so an admin can retry a bounced
    invite without the original log row swallowing it.

    The dedup key is built from `invite.token`, not `invite.id`: SQLite reuses
    row ids after a DELETE, and withdrawing an invite deletes it — an id-keyed
    send would be silently deduped away for whoever inherited the id next."""
    ctx = _invite_ctx(session, invite)
    locale = get_settings().default_locale
    subject, html, text = render_email(session, "invite", locale, ctx)
    if not (subject or html or text):
        return False  # template blanked out by an admin -> nothing to send
    attempt = f":resend:{uuid.uuid4().hex}" if resend else ""
    return _send_deduped(
        session,
        recipient_id=None,
        invite_id=invite.id,
        sub_id=None,
        ntype=NotificationType.invite,
        channel=NotificationChannel.email,
        dedup_key=f"invite:{invite.token}:email{attempt}",
        sender=lambda: mail_service.send_email(
            invite.email, subject, text, html=html or None
        ),
    )



# ---- Renewals: tell the manager about a request, the user about the payment ----

def _renewal_ctx(recipient: AppUser, user: AppUser, plan: Plan, sub: Subscription,
                 renewal: Renewal) -> dict:
    """Context for manager_renewal_request and user_renewal_paid (send + preview)."""
    return {
        "name": recipient.real_name,
        "user_name": user.real_name,
        "plan_name": plan.name,
        "expiry_date": local_date(sub.expiry_at).isoformat() if sub.expiry_at
        else "" if plan.metering else "—",
        "periods": renewal.periods or 1,
        "amount_eur": f"{renewal.amount_cents / 100:.2f}",
        "note": renewal.causale or "",
        "left": meter.left_text(plan, sub, recipient.locale) if meter.counted(plan, sub) else "",
    }


def _renewal_request_recipients(session: Session, user: AppUser) -> list[AppUser]:
    """The user's manager; without an active one, every admin (or nobody would
    know)."""
    mgr = _active_manager(session, user)
    if mgr is not None:
        return [mgr]
    return [
        u for u in session.exec(
            select(AppUser)
            .where(AppUser.is_active.is_(True))
            .where(AppUser.role.in_((Role.admin, Role.superadmin)))
        ).all() if u.id != user.id
    ]


def _notify_renewal(session, renewal, recipients, ntype, type_, key) -> int:
    sub = session.get(Subscription, renewal.subscription_id)
    plan = session.get(Plan, renewal.plan_id)
    user = session.get(AppUser, sub.user_id) if sub else None
    if user is None or plan is None:
        return 0
    sent = 0
    with mail_service.bulk_session():
        for rcpt in recipients(user):
            ctx = _renewal_ctx(rcpt, user, plan, sub, renewal)
            for channel, send in _CHANNELS:
                sent += send(
                    session, recipient=rcpt, sub_id=sub.id, ntype=ntype, type_=type_,
                    dedup_key=f"{key(sub)}:{rcpt.id}:{channel}", ctx=ctx,
                )
    return sent


def notify_renewal_request(session: Session, renewal: Renewal) -> int:
    """One alert a day per subscription period: cancelling and asking again must
    not flood the manager (the app always shows the current request)."""
    return _notify_renewal(
        session, renewal, lambda user: _renewal_request_recipients(session, user),
        NotificationType.renewal_request, "manager_renewal_request",
        lambda sub: f"renreq:{sub.id}:{sub.expiry_at and local_date(sub.expiry_at)}"
                    f":{local_date(utcnow())}",
    )


def notify_renewal_paid(session: Session, renewal: Renewal) -> int:
    plan = session.get(Plan, renewal.plan_id)
    topup = plan is not None and plan.metering is not None
    return _notify_renewal(
        session, renewal, lambda user: [user] if user.is_active else [],
        NotificationType.topup_paid if topup else NotificationType.renewal_paid,
        "user_topup_paid" if topup else "user_renewal_paid",
        lambda sub: f"renpaid:{renewal.id}",
    )


def send_renewal_notice(renewal_id: int, *, paid: bool) -> None:
    """Background task of the renewal routes: own session, because the request's
    is closed by then, and a slow mail server must not hold the page."""
    from app.db import engine

    try:
        with Session(engine) as session:
            renewal = session.get(Renewal, renewal_id)
            if renewal is None:
                return  # cancelled in the meantime
            (notify_renewal_paid if paid else notify_renewal_request)(session, renewal)
    except Exception:  # noqa: BLE001 - the renewal itself is already saved
        log.exception("renewal notice failed (renewal=%s, paid=%s)", renewal_id, paid)


# ---- Welcome / onboarding (one-time, on activation) ----

def _welcome_ctx(session: Session, user: AppUser, plan: Plan, sub: Subscription) -> dict:
    from app.services.telegram_link import make_link_token

    if sub.expiry_at is not None:
        exp_str = local_date(sub.expiry_at).isoformat()
    elif meter.counted(plan, sub):
        exp_str = meter.left_text(plan, sub, user.locale)
    else:
        exp_str = translate(N_("Unlimited"), user.locale).lower()
    public_url = runtime_config.overseerr_config()["public_url"]
    username = runtime_config.telegram_config()["username"]
    tg_link = (
        f"https://t.me/{username}?start={make_link_token(user.id, bind=user.telegram_id or '')}"
        if username else ""
    )
    return {
        "name": user.real_name,
        "plan_name": plan.name,
        "expiry_date": exp_str,
        "public_url": public_url,
        "telegram_link": tg_link,
    }


def notify_welcome(session: Session, user: AppUser, plan: Plan,
                   sub: Subscription) -> None:
    """One-time onboarding message on each available channel (idempotent)."""
    ctx = _welcome_ctx(session, user, plan, sub)
    _send_email(
        session, recipient=user, sub_id=sub.id, ntype=NotificationType.welcome,
        type_="welcome", dedup_key=f"welcome:{user.id}:email", ctx=ctx,
    )
    _send_telegram(
        session, recipient=user, sub_id=sub.id, ntype=NotificationType.welcome,
        type_="welcome", dedup_key=f"welcome:{user.id}:telegram", ctx=ctx,
    )


# ---- Manual "send reminder now" (off the daily cycle, fresh dedup key) ----

def notify_expiry_manual(session: Session, sub: Subscription) -> int:
    """Re-fire the current expiry reminder NOW. Each click gets a unique dedup
    key (full timestamp) so a manual send is never blocked by a daily bucket or
    an earlier click — managers test/resend on demand. Returns messages sent."""
    user = session.get(AppUser, sub.user_id)
    plan = session.get(Plan, sub.plan_id)
    if user is None or plan is None:
        return 0
    if meter.counted(plan, sub) and (sub.balance <= 0 or sub.expiry_at is None):
        return notify_time(session, sub, over=sub.balance <= 0)
    if sub.expiry_at is None:
        return 0
    today = local_date(utcnow())
    # Real (possibly negative) days so an already-overdue user gets the overdue /
    # suspended copy, not a wrong "expires in 0 days". Mirrors notify_expiry.
    days = (local_date(sub.expiry_at) - today).days
    overdue = days <= 0
    ntype = _ntype_for(days)
    exp = local_date(sub.expiry_at).isoformat()
    tag = "ovd" if overdue else "exp"
    user_type = _expiry_type(plan, days)
    stamp = uuid.uuid4().hex  # unique per click -> every manual send fires, none deduped
    ctx = _expiry_ctx(session, user, plan, exp, days)
    sent = 0
    sent += _send_email(
        session, recipient=user, sub_id=sub.id, ntype=ntype, type_=user_type,
        dedup_key=f"{tag}:{sub.id}:manual:{stamp}:{exp}:user:email", ctx=ctx,
    )
    sent += _send_telegram(
        session, recipient=user, sub_id=sub.id, ntype=ntype, type_=user_type,
        dedup_key=f"{tag}:{sub.id}:manual:{stamp}:{exp}:user:telegram", ctx=ctx,
    )
    sent += _send_push(
        session, recipient=user, sub_id=sub.id, ntype=ntype, type_=user_type,
        dedup_key=f"{tag}:{sub.id}:manual:{stamp}:{exp}:user:push", ctx=ctx,
    )
    return sent


# ---- Background job that went wrong: superadmins, push only ----

def _job_problem_ctx(job_id: str, locale: str) -> dict:
    from app import i18n
    from app.scheduler import job_by_id

    job = job_by_id(job_id)
    return {"job": i18n.translate(job["label"], locale) if job else job_id}


def notify_job_problem(job_id: str, status: str) -> None:
    """At most one a day per job: some run every few hours. Never raises."""
    from app.db import engine

    type_ = {job_runs.FAILED: "job_failed", job_runs.PARTIAL: "job_partial"}.get(status)
    if type_ is None:
        return
    try:
        with Session(engine) as session:
            for user in session.exec(
                select(AppUser).where(AppUser.role == Role.superadmin)
                .where(AppUser.is_active.is_(True))
            ).all():
                _send_push(
                    session, recipient=user, sub_id=None,
                    ntype=NotificationType.job_problem, type_=type_,
                    dedup_key=f"{type_}:{job_id}:{local_date(utcnow())}:{user.id}:push",
                    ctx=_job_problem_ctx(job_id, user.locale),
                )
    except Exception:  # noqa: BLE001 - the outcome is on the home page anyway
        log.exception("job problem push failed (job=%s)", job_id)


# ---- Retention: prune old notification_log rows (admin-configured) ----

def send_bulk_reminders(user_ids: list[int], actor_id: int) -> None:
    """Background task of the users list: the manual reminder for each user,
    on one mail connection, with the same audit entry as the single button."""
    from app.db import engine
    from app.services import audit
    from app.services.subscriptions import get_current_subscription

    with Session(engine) as session, mail_service.bulk_session():
        for user_id in user_ids:
            try:
                sub = get_current_subscription(session, user_id)
                if sub is None:
                    continue
                sent = notify_expiry_manual(session, sub)
                audit.record(session, actor_id, "send_reminder", "subscription", sub.id,
                             {"sent": sent})
            except Exception:  # noqa: BLE001 - the others still get theirs
                session.rollback()
                log.exception("bulk reminder failed (user=%s)", user_id)


def prune_old_notifications(session: Session, today: datetime | None = None) -> int:
    """Delete notification_log rows older than the configured retention window.
    0 = keep forever (unset defaults to 30 days). Returns the number of rows deleted.

    Some rows are also what stops a second send, and outlive the window:
    - welcome and trial_removal go out once per person / per expiry, however long
      ago that was: never pruned;
    - reminders can be sent again for as long as their step is caught up on
      (CATCH_UP_DAYS), so those rows stay at least that long."""
    days = runtime_config.notification_retention_days()
    if days <= 0:
        return 0
    now = today or utcnow()
    cutoff = now - timedelta(days=days)
    result = session.exec(
        delete(NotificationLog)
        .where(NotificationLog.sent_at < cutoff)
        .where(NotificationLog.type.not_in(
            (NotificationType.welcome, NotificationType.trial_removal)))
        .where(or_(
            NotificationLog.sent_at < now - timedelta(days=CATCH_UP_DAYS + 2),
            NotificationLog.type.not_in((
                NotificationType.expiry_reminder, NotificationType.overdue_reminder,
                NotificationType.library_end)),
        ))
    )
    session.commit()
    return result.rowcount or 0

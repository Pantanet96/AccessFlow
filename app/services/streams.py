"""Hours and credit plans, and the streams at the same time: once a minute.

Asks Plex who is playing only while somebody has such a plan. What was watched
is never stored, only how much is left; nothing at all is stored about anybody
else. A minute seen playing counts as a minute, so what is counted is right on
average, and time while AccessFlow is off is not counted.
"""
import json
import logging
import time

from sqlalchemy import func, or_, update
from sqlmodel import Session, select

from app.i18n import N_, translate
from app.models import (
    AppUser, Plan, Role, Subscription, SubscriptionStatus, local_date, utcnow,
)
from app.services import access_service, audit, job_runs, meter, notifications, plex_service

log = logging.getLogger("pum.streams")

MAX_ELAPSED = 150      # seconds: a longer gap (Plex off, a pause) is not all viewing
TOLERATED = 5          # minutes without an answer before it is a problem: Plex restarts
NOTED_EVERY = 3600     # a player that keeps retrying is one line an hour in the log

OVER_TEXT = {
    "hours": N_("The hours of your plan are finished. Write to %(name)s to go on."),
    "credit": N_("Your credit is finished. Write to %(name)s to go on."),
}
LIMIT_TEXT = N_("Your plan allows %(n)d stream(s) at the same time.")

_last: float | None = None        # when it was last read
_silent = 0                       # readings in a row without an answer
_crowded: set[int] = set()        # people over their limit at the last reading
_noted: dict[tuple, float] = {}   # (person, reason) -> when it was last logged


def reset() -> None:
    global _last, _silent
    _last, _silent = None, 0
    _crowded.clear()
    _noted.clear()


def _watched(session: Session) -> list[tuple[AppUser, Subscription, Plan]]:
    """Current subscriptions with something to count or to limit."""
    rows = session.exec(
        select(AppUser, Subscription, Plan)
        .join(Subscription, Subscription.user_id == AppUser.id)
        .join(Plan, Plan.id == Subscription.plan_id)
        .where(AppUser.is_active.is_(True))
        .where(AppUser.plex_removed_at.is_(None))
        .where(AppUser.role != Role.superadmin)  # the server is theirs
        .where(Subscription.status != SubscriptionStatus.cancelled)
        .where(or_(Plan.hours.is_not(None), Plan.rate_cents.is_not(None),
                   Plan.max_streams.is_not(None)))
        .order_by(Subscription.created_at)
    ).all()
    # Suspended means without libraries: nothing can be playing, or not for long.
    return [r for r in {u.id: (u, s, p) for u, s, p in rows}.values() if not r[0].access_suspended]


def watch(session: Session) -> str | None:
    global _last, _silent
    people = _watched(session)
    if not people:
        _last = None  # the time until somebody has one is nobody's
        return job_runs.SKIPPED
    try:
        playing = plex_service.streams()
    except plex_service.PlexNotConnected:
        job_runs.report("plex_not_connected")
        return job_runs.SKIPPED
    except Exception as exc:  # noqa: BLE001 - tried again in a minute
        _silent += 1
        log.info("Plex did not say who is playing: %s", job_runs.describe(exc))
        if _silent < TOLERATED:
            return None
        job_runs.report("streams_unreachable")
        return job_runs.FAILED
    _silent = 0
    now = time.monotonic()
    elapsed = 0 if _last is None else min(MAX_ELAPSED, round(now - _last))
    _last = now
    for user, sub, plan in people:
        mine = [s for s in playing if _is_theirs(s, user)]
        try:
            _one(session, user, sub, plan, mine, elapsed)
        except Exception as exc:  # noqa: BLE001 - the others still count
            session.rollback()
            log.exception("streams of user %s", user.id)
            job_runs.report("error", job_runs.describe(exc))
    _crowded.intersection_update({u.id for u, _s, _p in people})
    return None


def _is_theirs(stream, user: AppUser) -> bool:
    if user.plex_account_id:
        return stream.user_id == user.plex_account_id
    return bool(user.plex_username) and stream.username.lower() == user.plex_username.lower()


def _one(session, user, sub, plan, mine, elapsed) -> None:
    if plan.metering:
        _charge(session, sub, plan, sum(s.video and not s.paused for s in mine) * elapsed)
        if meter.over(plan, sub, utcnow()):
            _crowded.discard(user.id)
            _ended(session, user, sub, plan, mine)
            return
        _warn(session, sub, plan)
    _limit(session, user, plan, mine)


def _charge(session: Session, sub: Subscription, plan: Plan, seconds: int) -> None:
    if not seconds or not meter.counted(plan, sub) or sub.balance <= 0:
        return
    left = Subscription.balance - seconds * meter.cost(plan, sub)
    # In the database, not on the copy read before: a top-up may be coming in.
    session.execute(
        update(Subscription).where(Subscription.id == sub.id)
        .where(Subscription.balance.is_not(None))
        .values(balance=func.max(0, left)).execution_options(synchronize_session=False))
    session.commit()
    session.refresh(sub)


def _warn(session: Session, sub: Subscription, plan: Plan) -> None:
    if not meter.counted(plan, sub):
        return
    step = meter.notice(plan, sub)
    if step > sub.balance_step:
        sub.balance_step = step  # first: one attempt, not one a minute
        session.add(sub)
        session.commit()
        notifications.notify_time(session, sub, over=False)


def _ended(session, user, sub, plan, mine) -> None:
    if sub.balance_step != meter.OVER:
        used_up = meter.used_up(plan, sub)
        sub.balance_step = meter.OVER
        sub.status = SubscriptionStatus.expired
        if used_up and (sub.expiry_at is None or local_date(sub.expiry_at) >= local_date(utcnow())):
            sub.expiry_at = utcnow()
        sub.finishing = json.dumps([s.key for s in mine]) if plan.let_finish and mine else None
        session.add(sub)
        session.commit()
        if used_up:  # by date: the reminders of every plan already say so
            notifications.notify_time(session, sub, over=True)
    spared = set(json.loads(sub.finishing)) if sub.finishing else set()
    still = [s for s in mine if s.key in spared]
    if sub.finishing and not still:
        sub.finishing = None
        session.add(sub)
        session.commit()
    text = translate(OVER_TEXT[plan.metering], user.locale) % {
        "name": notifications.contact_name(session, user)}
    _stop(session, user, [s for s in mine if s.key not in spared], text, "over")
    if plan.cut_sharing and not still:
        if access_service.suspend(session, user):
            audit.record(session, None, "suspend_access", "app_user", user.id)
        else:
            job_runs.report("suspend_failed", user.real_name)


def _limit(session, user, plan, mine) -> None:
    """The newest ones over the limit, if they still are a minute later: moving
    from the phone to the TV shows both for a while."""
    active = sorted((s for s in mine if s.video and not s.paused), key=lambda s: s.number)
    if not plan.max_streams or len(active) <= plan.max_streams:
        _crowded.discard(user.id)
        return
    if user.id not in _crowded:
        _crowded.add(user.id)
        return
    text = translate(LIMIT_TEXT, user.locale) % {"n": plan.max_streams}
    _stop(session, user, active[plan.max_streams:], text, "limit")


def _stop(session, user, streams, text: str, reason: str) -> None:
    stopped = 0
    for s in streams:
        try:
            plex_service.stop_stream(s.id, text)
            stopped += 1
        except plex_service.PlexPassNeeded:
            job_runs.report("plex_pass_needed")
            return
        except Exception as exc:  # noqa: BLE001 - tried again in a minute
            log.warning("stream of user %s not stopped: %s", user.id, job_runs.describe(exc))
            job_runs.report("stream_not_stopped", user.real_name)
    now, key = time.monotonic(), (user.id, reason)
    if stopped and now - _noted.get(key, -NOTED_EVERY) >= NOTED_EVERY:
        _noted[key] = now
        audit.record(session, None, "stream_stopped", "app_user", user.id, {"reason": reason})

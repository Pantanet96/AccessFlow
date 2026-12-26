"""Core subscription + two-step renewal engine.

Rules:
- Expiry on renewal: new_expiry = max(today, current_expiry) + plan_duration.
- F&F (is_unlimited): expiry is None (never expires); not renewable.
- Trial: expiry = start + trial_days (<= TRIAL_MAX_DAYS). Not renewed like a
  paid plan: it is extended (extend_trial) or converted to a paid plan through
  a pending renewal (convert_trial).
- Changing a plan never grants paid time: F&F clears expiry; switching away
  from unlimited sets expiry to now (a renewal then adds time); paid->paid
  keeps the current expiry (new price/duration apply at the next renewal).
- Hours and credit plans (Plan.metering, services/meter.py) are paid beforehand:
  given to somebody they start full and paid, a renewal adds to what is left, and
  the expiry is only the last day to use it (None = no last day). When nothing is
  left the expiry becomes that moment, so "expired" means the same everywhere.
"""
from datetime import datetime, timedelta

from dateutil.relativedelta import relativedelta
from sqlalchemy import update
from sqlmodel import Session, select

from app.models import (
    AppUser,
    Plan,
    Renewal,
    RenewalStatus,
    Subscription,
    SubscriptionStatus,
    from_local,
    to_local,
    utcnow,
)
from app.services import meter

TRIAL_MAX_DAYS = 30
TRIAL_DEFAULT_DAYS = 7  # when neither the form nor the plan says how many
MAX_PERIODS = 60  # matches the UI cap; guards against absurd values (e.g. 1e9)
                  # that would overflow relativedelta -> 500 on "confirm paid".


def compute_expiry(
    base: datetime,
    plan: Plan,
    trial_days: int | None = None,
    periods: int = 1,
) -> datetime | None:
    if plan.is_unlimited:
        return None
    if plan.is_trial:
        # trial length: explicit override, else the plan's own configured days
        # (periods doesn't apply to trials — they're not renewable)
        days = min(trial_days or plan.duration_days or TRIAL_DEFAULT_DAYS, TRIAL_MAX_DAYS)
        return from_local(to_local(base) + timedelta(days=days))
    if plan.metering and not (plan.duration_months or plan.duration_days):
        return None  # to be used whenever they like
    periods = max(1, min(MAX_PERIODS, periods))
    delta = relativedelta()
    if plan.duration_months:
        delta += relativedelta(months=plan.duration_months * periods)
    if plan.duration_days:
        delta += relativedelta(days=plan.duration_days * periods)
    # On the wall clock: 1 March 00:30 in Rome is still February in UTC, and a
    # month from there ended on 28 March.
    return from_local(to_local(base) + delta)


def get_active_subscription(
    session: Session, user_id: int
) -> Subscription | None:
    stmt = (
        select(Subscription)
        .where(Subscription.user_id == user_id)
        .where(Subscription.status == SubscriptionStatus.active)
        .order_by(Subscription.created_at.desc())
    )
    return session.exec(stmt).first()


def get_current_subscription(
    session: Session, user_id: int
) -> Subscription | None:
    """Latest subscription that is still active OR already expired (overdue).

    run_expiry_scan flips a sub to `expired` the first day past its expiry date,
    but such a user still holds Plex/Overseerr access and is still owed action.
    Enforcement (auto-suspend) and collect surfaces (digest/worklist/reports) must
    keep seeing them — the active-only `get_active_subscription` drops them, so
    reconcile would never suspend and digests would omit the most overdue user."""
    stmt = (
        select(Subscription)
        .where(Subscription.user_id == user_id)
        .where(
            Subscription.status.in_(
                (SubscriptionStatus.active, SubscriptionStatus.expired)
            )
        )
        .order_by(Subscription.created_at.desc())
    )
    return session.exec(stmt).first()


def lock(session: Session, sub: Subscription) -> None:
    """Nobody else writes until the commit, and `sub` is as it is now: a payment,
    a gift and the minutes watched can come in at the same moment, and each adds
    to what it read."""
    session.execute(
        update(Subscription).where(Subscription.id == sub.id)
        .values(status=Subscription.status).execution_options(synchronize_session=False))
    session.refresh(sub)


def create_subscription(
    session: Session,
    user: AppUser,
    plan: Plan,
    *,
    trial_days: int | None = None,
    start: datetime | None = None,
    periods: int = 1,
) -> Subscription:
    start = start or utcnow()
    expiry = compute_expiry(start, plan, trial_days, periods=periods)

    # Current, not active: an overdue sub left `expired` beside the new one
    # would keep firing overdue reminders and stay payable from /requests.
    existing = get_current_subscription(session, user.id)
    if existing is not None:
        existing.status = SubscriptionStatus.cancelled
        session.add(existing)

    sub = Subscription(
        user_id=user.id,
        plan_id=plan.id,
        start_at=start,
        expiry_at=expiry,
        status=SubscriptionStatus.active,
    )
    if plan.metering:
        meter.set_balance(sub, meter.grant(plan, max(1, min(MAX_PERIODS, periods))))
    session.add(sub)
    session.commit()
    session.refresh(sub)
    return sub


def record_setup_payment(
    session: Session,
    sub: Subscription,
    plan: Plan,
    *,
    actor_id: int | None,
    collected_by: int | None,
    periods: int = 1,
    causale: str = "Initial setup",
    paid_at: datetime | None = None,
) -> Renewal | None:
    """Log the up-front payment of a first paid-plan setup as a *paid* renewal so
    the money shows in earnings and the renewals history. Does NOT touch expiry
    (create_subscription already set it). No-op for trial/unlimited/non-paid."""
    if not plan.is_paid or plan.is_trial or plan.is_unlimited:
        return None
    periods = max(1, min(MAX_PERIODS, periods))
    when = paid_at or sub.start_at or utcnow()
    renewal = Renewal(
        subscription_id=sub.id,
        plan_id=plan.id,
        periods=periods,
        amount_cents=plan.price_cents * periods,
        status=RenewalStatus.paid,
        due_at=sub.start_at or when,
        paid_at=when,
        causale=causale,
        created_by=actor_id,
        collected_by=collected_by,
    )
    session.add(renewal)
    session.commit()
    session.refresh(renewal)
    return renewal


def change_plan(
    session: Session,
    sub: Subscription,
    new_plan: Plan,
    *,
    trial_days: int | None = None,
    start: datetime | None = None,
    periods: int = 1,
    actor_id: int | None = None,
    collected_by: int | None = None,
    paid_later: bool = False,
) -> Subscription:
    """`paid_later`: a pending renewal follows, so an hours or credit plan does
    not start full."""
    lock(session, sub)
    old_plan = session.get(Plan, sub.plan_id)
    from_non_paid = old_plan is None or old_plan.is_unlimited or old_plan.is_trial
    was_metered = bool(old_plan and old_plan.metering) and not from_non_paid
    used_up = meter.used_up(old_plan, sub)
    keeps_balance = (
        new_plan.metering is not None and sub.balance is not None and old_plan is not None
        and new_plan.metering == old_plan.metering and not new_plan.is_trial
        and (was_metered or paid_later))
    if sub.plan_id != new_plan.id:
        # An open renewal is priced and timed for the old plan: paid after the
        # switch it billed the old price, or put an expiry on an unlimited sub.
        pending = get_pending_renewal(session, sub.id)
        if pending is not None:
            session.delete(pending)
    sub.plan_id = new_plan.id
    sub.wont_renew = False
    upfront_charge = False
    if not keeps_balance:
        # Waiting for the payment: used up stays used up, the rest of a trial by
        # days goes on by days.
        meter.set_balance(sub, 0 if new_plan.metering and used_up else None)
        if sub.balance == 0:
            sub.balance_step = meter.OVER  # they already know
        if new_plan.metering and not paid_later:
            meter.set_balance(sub, meter.grant(new_plan, max(1, min(MAX_PERIODS, periods))))
    if new_plan.metering != "credit":
        sub.rate_cents = None
    if new_plan.is_unlimited:
        sub.expiry_at = None
    elif new_plan.metering and keeps_balance:
        pass
    elif new_plan.metering and new_plan.is_paid and not paid_later:
        # What is left of the old plan can't be turned into hours: this one
        # starts now, paid like a first assignment.
        sub.start_at = start or utcnow()
        sub.expiry_at = compute_expiry(sub.start_at, new_plan, periods=periods)
        upfront_charge = True
    elif new_plan.is_trial:
        base = start or utcnow()
        sub.expiry_at = compute_expiry(base, new_plan, trial_days)
        if start:
            sub.start_at = start
    elif start is not None and (from_non_paid or was_metered):
        # Manual start when moving Trial/F&F -> paid (import an already-paying
        # user, or fix a wrong start). Grants `periods` periods from that date,
        # like a first assignment. paid -> paid never honors start (keeps expiry).
        sub.start_at = start
        sub.expiry_at = compute_expiry(start, new_plan, periods=periods)
        upfront_charge = True
    elif sub.expiry_at is None or was_metered:
        # Leaving unlimited for a paid plan, no manual start: term starts now,
        # renew to add time. The last day to use some hours is not paid time.
        sub.expiry_at = utcnow()
    # paid -> paid (or no eligible manual start): keep current expiry untouched.
    sub.status = (SubscriptionStatus.expired
                  if new_plan.metering and meter.over(new_plan, sub, utcnow())
                  else SubscriptionStatus.active)
    session.add(sub)
    session.commit()
    session.refresh(sub)
    if upfront_charge:
        # Same up-front payment as a first paid-setup (record_setup_payment) —
        # without this, money collected right at the upgrade never appears in
        # earnings/reports (no Renewal row is ever created for this path).
        record_setup_payment(
            session, sub, new_plan, actor_id=actor_id, collected_by=collected_by,
            periods=periods, causale="Plan upgrade", paid_at=start or sub.start_at,
        )
    return sub


def add_time(plan: Plan, sub: Subscription, *, days: int = 0, units: int = 0) -> Subscription:
    """More days and, on an hours or credit plan, more of it (meter.py units).
    From today if it is already over: the lapsed days are not owed back. Nobody
    gets a last day who had none. Only the object changes: see give_time."""
    now = utcnow()
    ended, used_up = meter.over(plan, sub, now), meter.used_up(plan, sub)
    if units and sub.balance is not None:
        meter.set_balance(sub, sub.balance + units)
    if sub.expiry_at is not None:
        if units and compute_expiry(now, plan) is None and used_up:
            sub.expiry_at = None  # it was only when the credit finished
        elif days:
            sub.expiry_at = max(now, sub.expiry_at) + timedelta(days=days)
        elif ended and not meter.used_up(plan, sub):
            # Hours alone, after the end: they need days to be used in.
            sub.expiry_at = compute_expiry(now, plan)
    if not meter.over(plan, sub, now):
        sub.status = SubscriptionStatus.active
        if ended:
            sub.balance_step, sub.finishing = 0, None
    return sub


def give_time(session: Session, sub: Subscription, *, days: int = 0, units: int = 0) -> Subscription:
    """add_time on a real one. Saved by the caller."""
    lock(session, sub)
    add_time(session.get(Plan, sub.plan_id), sub, days=days, units=units)
    session.add(sub)
    return sub


def extend_trial(session: Session, sub: Subscription, days: int, hours: int = 0) -> Subscription:
    """Give a trial `days` more days (1..TRIAL_MAX_DAYS), and `hours` if it is by
    the hour: from today if it has already run out, else from its current expiry.
    Access is re-granted by the caller (access_service.reactivate)."""
    plan = session.get(Plan, sub.plan_id)
    if plan is None or not plan.is_trial:
        raise ValueError("Only a trial can be extended")
    if not 1 <= days <= TRIAL_MAX_DAYS:
        raise ValueError(f"Trial extension must be 1-{TRIAL_MAX_DAYS} days")
    if not 0 <= hours <= meter.MAX_HOURS:
        raise ValueError(f"Trial extension must be 0-{meter.MAX_HOURS} hours")
    if meter.used_up(plan, sub) and not hours:
        raise ValueError("No hours left: say how many more")
    if sub.expiry_at is None:
        sub.expiry_at = utcnow()
    give_time(session, sub, days=days, units=hours * meter.HOUR)
    sub.wont_renew = False
    session.commit()
    session.refresh(sub)
    return sub


def convert_trial(
    session: Session,
    sub: Subscription,
    new_plan: Plan,
    *,
    periods: int = 1,
    actor_id: int | None,
    collected_by: int | None,
) -> Renewal:
    """Move a trial onto a paid plan through the classic two-step renewal: the
    plan switches now and a *pending* renewal is opened; paying it
    (mark_renewal_paid) adds the paid time from today -- or from the trial's end
    if it is still running -- and the pay route re-grants access."""
    plan = session.get(Plan, sub.plan_id)
    if plan is None or not plan.is_trial:
        raise ValueError("Only a trial can be converted")
    if not new_plan.is_paid or new_plan.is_trial or new_plan.is_unlimited:
        raise ValueError("A trial can only be converted to a paid plan")
    # No start date: the trial's expiry is kept, so the payment's base is
    # max(today, trial end) and no paid time is granted before the payment.
    change_plan(session, sub, new_plan, paid_later=True)
    return create_renewal(
        session, sub, actor_id=actor_id, collected_by=collected_by,
        due_at=utcnow(), periods=periods,
    )


def create_renewal(
    session: Session,
    sub: Subscription,
    *,
    actor_id: int | None,
    collected_by: int | None,
    due_at: datetime | None = None,
    periods: int = 1,
) -> Renewal:
    plan = session.get(Plan, sub.plan_id)
    if plan is None or not plan.is_paid or plan.is_trial or plan.is_unlimited:
        raise ValueError("Only paid, non-trial plans can be renewed")
    # One open renewal per sub: a double click used to create two, and paying
    # both extended the sub twice. The existing one is returned as-is.
    existing = get_pending_renewal(session, sub.id)
    if existing is not None:
        return existing
    periods = max(1, min(MAX_PERIODS, periods))
    renewal = Renewal(
        subscription_id=sub.id,
        plan_id=plan.id,
        periods=periods,
        amount_cents=plan.price_cents * periods,
        status=RenewalStatus.pending,
        due_at=due_at or sub.expiry_at or utcnow(),
        created_by=actor_id,
        collected_by=collected_by,
    )
    session.add(renewal)
    sub.wont_renew = False  # changed their mind
    session.add(sub)
    session.commit()
    session.refresh(renewal)
    return renewal


def set_wont_renew(session: Session, sub: Subscription, value: bool) -> None:
    """The user said they won't renew (or changed their mind). Their access
    stays until the expiry; an open renewal nobody will pay goes away."""
    if value:
        if sub.expiry_at is None:
            raise ValueError("Only a subscription with an expiry can end")
        pending = get_pending_renewal(session, sub.id)
        if pending is not None:
            session.delete(pending)
    sub.wont_renew = value
    session.add(sub)
    session.commit()


def mark_renewal_paid(
    session: Session,
    renewal: Renewal,
    *,
    causale: str,
    paid_at: datetime | None = None,
) -> Renewal:
    if not causale or not causale.strip():
        raise ValueError("causale is required to mark a renewal as paid")
    # Only a still-pending renewal may be paid. Without this, a re-POST (double
    # click, browser retry, deliberate replay) would extend expiry by another full
    # period with no new payment and could resurrect a cancelled subscription.
    # The database decides, not the copy read before: of two requests at the same
    # moment both would find it pending, and only one can change it.
    taken = session.execute(
        update(Renewal).where(Renewal.id == renewal.id)
        .where(Renewal.status == RenewalStatus.pending)
        .values(status=RenewalStatus.paid)
        .execution_options(synchronize_session=False)
    )
    if taken.rowcount != 1:
        session.rollback()
        raise ValueError("renewal is not pending (already paid or cancelled)")
    # The other request may have moved the expiry since it was read.
    session.expire_all()
    renewal = session.get(Renewal, renewal.id)
    renewal.causale = causale.strip()
    renewal.paid_at = paid_at or utcnow()
    session.add(renewal)

    sub = session.get(Subscription, renewal.subscription_id)
    plan = session.get(Plan, renewal.plan_id)
    now = utcnow()
    base = max(now, sub.expiry_at) if sub.expiry_at else now
    sub.expiry_at = compute_expiry(base, plan, periods=renewal.periods or 1)
    if plan.metering:
        meter.set_balance(sub, (sub.balance or 0) + meter.grant(
            plan, renewal.periods or 1, renewal.amount_cents))
    sub.status = SubscriptionStatus.active
    session.add(sub)

    session.commit()
    session.refresh(renewal)
    return renewal


def list_plans(session: Session, only_active: bool = True) -> list[Plan]:
    stmt = select(Plan)
    if only_active:
        stmt = stmt.where(Plan.active.is_(True))
    return list(session.exec(stmt.order_by(Plan.price_cents)).all())


def get_plan_by_slug(session: Session, slug: str) -> Plan | None:
    return session.exec(select(Plan).where(Plan.slug == slug)).first()


def friends_plan(session: Session) -> Plan | None:
    """The free plan with no expiry, if it is still there (Family & Friends)."""
    free = [p for p in list_plans(session) if p.is_unlimited and not p.is_paid]
    return next((p for p in free if p.slug == "family_friends"), free[0] if free else None)


def get_pending_renewal(session: Session, sub_id: int) -> Renewal | None:
    return session.exec(
        select(Renewal)
        .where(Renewal.subscription_id == sub_id)
        .where(Renewal.status == RenewalStatus.pending)
    ).first()


def has_pending_renewal(session: Session, sub_id: int) -> bool:
    return get_pending_renewal(session, sub_id) is not None


def list_renewals(session: Session, sub_id: int) -> list[Renewal]:
    stmt = (
        select(Renewal)
        .where(Renewal.subscription_id == sub_id)
        .order_by(Renewal.created_at.desc())
    )
    return list(session.exec(stmt).all())

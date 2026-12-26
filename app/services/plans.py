"""SuperAdmin plan management (paid / trial / family&friends)."""
import json
import re

from sqlmodel import Session, select

from app.models import Invite, InviteStatus, Plan, Renewal, Subscription
from app.services.meter import MAX_HOURS, MAX_RATE_CENTS
from app.services.subscriptions import TRIAL_MAX_DAYS

PLAN_TYPES = ("paid", "hours", "credit", "trial", "family_friends")
MAX_STREAMS = 99
MAX_PRICE_CENTS = 100_000_000
MAX_MONTHS, MAX_DAYS = 120, 3650  # times 60 periods they are still a date


class PlanInUse(Exception):
    """Raised when deleting a plan still referenced by subscriptions/renewals."""


class PlanNoDuration(ValueError):
    """A paid plan with neither months nor days: every renewal added no time."""


class PlanNoHours(ValueError):
    """An hours plan without hours, or a credit plan without credit or price."""


def _apply_type(plan: Plan, plan_type: str, price_cents, months, days,
                hours=None, rate_cents=None) -> None:
    hours = min(hours or 0, MAX_HOURS) or None
    price_cents = min(price_cents or 0, MAX_PRICE_CENTS)
    months, days = min(months or 0, MAX_MONTHS) or None, min(days or 0, MAX_DAYS) or None
    rate_cents = min(rate_cents or 0, MAX_RATE_CENTS) or None
    # Before touching the plan: it may be bound to a session.
    if (plan_type == "hours" and not hours) or (
            plan_type == "credit" and not (rate_cents and (price_cents or 0) > 0)):
        raise PlanNoHours()
    plan.hours = hours if plan_type in ("hours", "trial") else None
    plan.rate_cents = rate_cents if plan_type == "credit" else None
    if plan_type == "trial":
        plan.is_trial = True
        plan.is_unlimited = False
        plan.is_paid = False
        plan.price_cents = 0
        plan.duration_months = None
        plan.duration_days = min(days or 0, TRIAL_MAX_DAYS) or None
    elif plan_type == "family_friends":
        plan.is_trial = False
        plan.is_unlimited = True
        plan.is_paid = False
        plan.price_cents = 0
        plan.duration_months = None
        plan.duration_days = None
    else:  # paid
        if plan_type == "paid" and not (months or days):
            raise PlanNoDuration()
        plan.is_trial = False
        plan.is_unlimited = False
        plan.is_paid = True
        plan.price_cents = max(0, price_cents or 0)
        plan.duration_months = months or None
        plan.duration_days = days or None


def _libs_json(libraries) -> str | None:
    return json.dumps(libraries) if libraries else None


def slugify(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")
    return s or "plan"


def _unique_slug(session: Session, base: str, exclude_id: int | None = None) -> str:
    slug = base
    i = 2
    while True:
        existing = session.exec(select(Plan).where(Plan.slug == slug)).first()
        if existing is None or existing.id == exclude_id:
            return slug
        slug = f"{base}_{i}"
        i += 1


def list_all(session: Session) -> list[Plan]:
    return list(session.exec(select(Plan).order_by(Plan.price_cents)).all())


def is_in_use(session: Session, plan_id: int) -> bool:
    if session.exec(
        select(Subscription).where(Subscription.plan_id == plan_id)
    ).first():
        return True
    if session.exec(
        select(Invite)
        .where(Invite.plan_id == plan_id)
        .where(Invite.status == InviteStatus.pending)
    ).first():
        return True
    return (
        session.exec(select(Renewal).where(Renewal.plan_id == plan_id)).first()
        is not None
    )


def create_plan(
    session: Session,
    *,
    name: str,
    plan_type: str,
    price_cents: int = 0,
    duration_months: int | None = None,
    duration_days: int | None = None,
    libraries: list[str] | None = None,
    offer_after_trial: bool = False,
    hours: int | None = None,
    rate_cents: int | None = None,
    cut_sharing: bool = False,
    let_finish: bool = False,
    max_streams: int | None = None,
) -> Plan:
    if plan_type not in PLAN_TYPES:
        plan_type = "paid"
    plan = Plan(
        name=name.strip(),
        slug=_unique_slug(session, slugify(name)),
        active=True,
        libraries=_libs_json(libraries),
    )
    _apply_type(plan, plan_type, price_cents, duration_months, duration_days, hours, rate_cents)
    _apply_rules(plan, cut_sharing, let_finish, max_streams)
    plan.offer_after_trial = offer_after_trial and plan.is_paid
    session.add(plan)
    session.commit()
    session.refresh(plan)
    return plan


def _apply_rules(plan: Plan, cut_sharing: bool, let_finish: bool, max_streams) -> None:
    metered = plan.metering is not None
    plan.cut_sharing = cut_sharing and metered
    plan.let_finish = let_finish and metered
    plan.max_streams = min(max_streams or 0, MAX_STREAMS) or None


def type_of(plan: Plan) -> str:
    if plan.is_trial:
        return "trial"
    if plan.is_unlimited:
        return "family_friends"
    return plan.metering or "paid"


def update_plan(
    session: Session,
    plan: Plan,
    *,
    name: str,
    price_cents: int,
    duration_months: int | None,
    duration_days: int | None,
    active: bool,
    libraries: list[str] | None = None,
    offer_after_trial: bool = False,
    hours: int | None = None,
    rate_cents: int | None = None,
    cut_sharing: bool = False,
    let_finish: bool = False,
    max_streams: int | None = None,
) -> Plan:
    plan_type = type_of(plan)  # fixed after creation
    if plan_type == "paid" and not (duration_months or duration_days):
        raise PlanNoDuration()  # before touching the session-bound plan
    # First: it refuses before changing anything.
    _apply_type(plan, plan_type, price_cents, duration_months, duration_days, hours, rate_cents)
    if name.strip():
        plan.name = name.strip()
    plan.active = active
    plan.libraries = _libs_json(libraries)
    _apply_rules(plan, cut_sharing, let_finish, max_streams)
    plan.offer_after_trial = offer_after_trial and plan.is_paid
    session.add(plan)
    session.commit()
    session.refresh(plan)
    return plan


def delete_plan(session: Session, plan: Plan) -> None:
    if is_in_use(session, plan.id):
        raise PlanInUse()
    # Accepted invites only keep plan_id as history; it would trip the FK.
    for inv in session.exec(select(Invite).where(Invite.plan_id == plan.id)).all():
        inv.plan_id = None
        session.add(inv)
    session.delete(plan)
    session.commit()

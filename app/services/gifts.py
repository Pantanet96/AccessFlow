"""Time for free: more days, hours or credit, without a payment.

Used for a present or to make up for a server that was down. It never counts as
income: it is in the activity log and in the person's history.
"""
from dataclasses import dataclass, replace

from sqlmodel import Session

from app.i18n import N_, translate
from app.models import AppUser, Plan, Subscription, SubscriptionStatus, utcnow
from app.services import meter
from app.services import subscriptions as sub_svc

MAX_DAYS = 365
MAX_HOURS = 1000
MAX_CREDIT_CENTS = 100_000
MAX_REASON = 200

# Why somebody gets nothing.
NO_PLAN = N_("no subscription")
OFF_PLEX = N_("no longer on Plex")
ENDED = N_("already finished")
NOTHING = N_("nothing to add on this plan")
NOT_ENOUGH = N_("finished: this is not enough to start again")


@dataclass(frozen=True)
class Gift:
    days: int = 0
    hours: int = 0
    credit_cents: int = 0

    def __bool__(self) -> bool:
        return bool(self.days or self.hours or self.credit_cents)

    def units(self) -> int:
        """In meter.py units: only one of the two is there, see part_for."""
        return (self.hours or self.credit_cents) * meter.HOUR

    def part_for(self, plan: Plan, sub: Subscription) -> "Gift":
        """What of it counts on their plan: days need a last day to move, and
        the moment the credit finished is not one."""
        kind = plan.metering if meter.counted(plan, sub) else None
        last_day = sub.expiry_at is not None and not (
            meter.used_up(plan, sub) and sub_svc.compute_expiry(utcnow(), plan) is None)
        return replace(
            self, days=self.days if last_day else 0,
            hours=self.hours if kind == "hours" else 0,
            credit_cents=self.credit_cents if kind == "credit" else 0)


def text(gift: Gift, locale: str) -> str:
    """"7 days + 3 h"."""
    from app.services.notification_templates import _fmt_money

    parts = []
    if gift.days:
        parts.append(translate(N_("1 day"), locale) if gift.days == 1
                     else translate(N_("%(n)d days"), locale) % {"n": gift.days})
    if gift.hours:
        parts.append(meter.hours_text(gift.hours * meter.HOUR, locale))
    if gift.credit_cents:
        parts.append(_fmt_money(f"{gift.credit_cents / 100:.2f}", locale))
    return " + ".join(parts)


@dataclass
class Row:
    """What a gift does to one person. Nothing is changed by making it."""
    user: AppUser
    gift: Gift = Gift()
    plan: Plan | None = None
    sub: Subscription | None = None
    after: Subscription | None = None  # a copy
    why_not: str = ""


def ended(plan: Plan, sub: Subscription) -> bool:
    return sub.status == SubscriptionStatus.expired or meter.over(plan, sub, utcnow())


def row(session: Session, user: AppUser, gift: Gift, *, also_ended: bool) -> Row:
    sub = sub_svc.get_current_subscription(session, user.id)
    plan = session.get(Plan, sub.plan_id) if sub else None
    if plan is None:
        return Row(user, why_not=NO_PLAN)
    if user.plex_removed_at is not None or sub.status == SubscriptionStatus.cancelled:
        return Row(user, why_not=OFF_PLEX)
    part = gift.part_for(plan, sub)
    if not part:
        return Row(user, plan=plan, sub=sub, why_not=NOTHING)
    if ended(plan, sub) and not also_ended:
        return Row(user, plan=plan, sub=sub, why_not=ENDED)
    after = sub_svc.add_time(
        plan, Subscription(**sub.model_dump()), days=part.days, units=part.units())
    if meter.over(plan, after, utcnow()):
        return Row(user, plan=plan, sub=sub, why_not=NOT_ENOUGH)
    return Row(user, part, plan, sub, after)

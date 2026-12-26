"""Hours and credit plans: what is left of them.

One whole number per subscription, so that nothing is lost by rounding a minute
at a time: seconds for an hours plan, cents x 3600 for credit. A second of
viewing then takes away exactly 1, or the price per hour in cents.

Nothing here reads Plex or the database: services/streams.py counts.
"""
from datetime import datetime

from app.i18n import N_, translate
from app.models import Plan, Subscription, local_date

HOUR = 3600
LOW, NEAR, OVER = 1, 2, 3  # notices, in order: 20% left, half an hour left, finished
LOW_SHARE = 5              # one fifth
NEAR_SECONDS = 1800
MAX_HOURS = 10_000         # a plan's
MAX_RATE_CENTS = 100_000


def grant(plan: Plan, periods: int = 1, amount_cents: int | None = None) -> int:
    """What a payment buys. Credit is the money paid, whatever the price is now."""
    if plan.metering == "hours":
        return plan.hours * HOUR * periods
    return (plan.price_cents * periods if amount_cents is None else amount_cents) * HOUR


def cost(plan: Plan, sub: Subscription) -> int:
    """Units a second of viewing takes away."""
    if plan.metering == "hours":
        return 1
    return sub.rate_cents or plan.rate_cents


def counted(plan: Plan | None, sub: Subscription | None) -> bool:
    return bool(plan and sub and plan.metering and sub.balance is not None)


def seconds_left(plan: Plan, sub: Subscription) -> int:
    return sub.balance // cost(plan, sub)


def used_up(plan: Plan | None, sub: Subscription | None) -> bool:
    return counted(plan, sub) and sub.balance <= 0


def over(plan: Plan, sub: Subscription, now: datetime) -> bool:
    """Finished, or past its last day: no grace, it is paid beforehand."""
    return used_up(plan, sub) or (
        sub.expiry_at is not None and local_date(now) > local_date(sub.expiry_at))


def notice(plan: Plan, sub: Subscription) -> int:
    """The notice what is left calls for now, 0 for none."""
    if sub.balance <= 0:
        return OVER
    left = seconds_left(plan, sub)
    full = (sub.balance_full or 0) // cost(plan, sub)
    if left <= NEAR_SECONDS < full:
        return NEAR
    return LOW if sub.balance * LOW_SHARE <= (sub.balance_full or 0) else 0


def set_balance(sub: Subscription, balance: int | None) -> None:
    """A new amount: the notices start again and nobody is finishing anything."""
    sub.balance = sub.balance_full = balance
    sub.balance_step = 0
    sub.finishing = None


def hours_text(seconds: int, locale: str) -> str:
    """"3 h 20 min", rounded down so that it never promises more."""
    hours, minutes = seconds // HOUR, seconds % HOUR // 60
    if not hours:
        return translate(N_("%(m)d min"), locale) % {"m": minutes}
    if not minutes:
        return translate(N_("%(h)d h"), locale) % {"h": hours}
    return translate(N_("%(h)d h %(m)d min"), locale) % {"h": hours, "m": minutes}


def left_parts(plan: Plan, sub: Subscription, locale: str) -> tuple[str, str]:
    """(hours left, "") or (credit left, the hours it is worth)."""
    from app.services.notification_templates import _fmt_money

    time = hours_text(seconds_left(plan, sub), locale)
    if plan.metering == "hours":
        return time, ""
    return _fmt_money(f"{sub.balance // HOUR / 100:.2f}", locale), time


def left_text(plan: Plan, sub: Subscription, locale: str) -> str:
    """The same in one line, for the messages."""
    left, worth = left_parts(plan, sub, locale)
    return translate(N_("%(money)s (about %(time)s)"), locale) % {
        "money": left, "time": worth} if worth else left


def add_to(info: dict, plan: Plan | None, sub: Subscription, locale: str) -> dict:
    """Completes user_status.expiry_meta for a plan that counts what is watched:
    the bar shows what is left, and running low counts as about to expire."""
    if not counted(plan, sub):
        return {**info, "left": None, "left_worth": "", "seconds": None, "credit_cents": None}
    pct = min(100, sub.balance * 100 // sub.balance_full) if sub.balance_full else 0
    cat = info["cat"]
    if sub.balance <= 0:
        cat = "expired"
    elif notice(plan, sub) and cat in ("later", "unlimited"):
        cat = "soon"
    left, worth = left_parts(plan, sub, locale)
    return {**info, "cat": cat, "pct": pct, "left": left, "left_worth": worth,
            "seconds": seconds_left(plan, sub),
            "credit_cents": sub.balance // HOUR if plan.metering == "credit" else None}

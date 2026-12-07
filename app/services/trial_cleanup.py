"""Lapsed trials still on the Plex server.

Expiry already hides the libraries (reconcile_all -> suspend), but the user
stays a Plex friend. TRIAL_REMOVAL_AFTER_DAYS after a trial ends without being
renewed, converted or extended, staff are asked to remove them from the server
(the reminder in notifications.run_trial_removal_reminders and the worklist
both read lapsed_trials, so they always agree).
"""
from sqlmodel import Session, select

from app.models import AppUser, Plan, local_date, utcnow
from app.services.subscriptions import get_current_subscription

TRIAL_REMOVAL_AFTER_DAYS = 15


def lapsed_trials(session: Session, users, today=None) -> list[dict]:
    """[{user, sub, plan, days_over}] for the given users whose current sub is a
    trial that ended >= TRIAL_REMOVAL_AFTER_DAYS ago, who are still active, on
    Plex and not removed yet. Most overdue first."""
    today = local_date(today or utcnow())
    rows = []
    for u in users:
        if not u.is_active or u.plex_removed_at is not None:
            continue
        if not (u.plex_email or u.plex_account_id):
            continue  # never on Plex: nothing to remove
        sub = get_current_subscription(session, u.id)
        if sub is None or sub.expiry_at is None:
            continue
        plan = session.get(Plan, sub.plan_id)
        if plan is None or not plan.is_trial:
            continue
        days_over = (today - local_date(sub.expiry_at)).days
        if days_over < TRIAL_REMOVAL_AFTER_DAYS:
            continue
        rows.append({"user": u, "sub": sub, "plan": plan, "days_over": days_over})
    rows.sort(key=lambda r: r["days_over"], reverse=True)
    return rows


def all_lapsed_trials(session: Session, today=None) -> list[dict]:
    users = session.exec(select(AppUser).where(AppUser.is_active.is_(True))).all()
    return lapsed_trials(session, users, today=today)

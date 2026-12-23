"""People to take off the Plex server.

Expiry already hides the libraries (reconcile_all -> suspend), but the user
stays a Plex friend. Nobody is ever removed automatically: the staff reminder
(notifications.run_removal_reminders) and the home page both read `due`, so
they always agree.
"""
from sqlmodel import Session, select

from app.models import AppUser, Plan, local_date, utcnow
from app.services.subscriptions import get_current_subscription, has_pending_renewal

REMOVAL_AFTER_DAYS = 15


def due(session: Session, users, today=None) -> list[dict]:
    """[{user, sub, plan, days_over}] for the given users still on Plex whose
    trial or paid plan ended: the day after for who said they won't renew,
    REMOVAL_AFTER_DAYS later (and past the grace) for the others. Not while a
    renewal waits for its payment. Most overdue first."""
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
        if plan is None or has_pending_renewal(session, sub.id):
            continue
        days_over = (today - local_date(sub.expiry_at)).days
        wait = 1 if sub.wont_renew else max(REMOVAL_AFTER_DAYS, u.grace_days + 1)
        if days_over < wait:
            continue
        rows.append({"user": u, "sub": sub, "plan": plan, "days_over": days_over})
    rows.sort(key=lambda r: r["days_over"], reverse=True)
    return rows


def all_due(session: Session, today=None) -> list[dict]:
    users = session.exec(select(AppUser).where(AppUser.is_active.is_(True))).all()
    return due(session, users, today=today)

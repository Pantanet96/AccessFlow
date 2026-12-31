"""Manager triage board: what needs action, scoped to the viewer's users.

Buckets (all scoped via users_svc.list_users_for):
- pending:        active sub with a pending renewal awaiting confirmation
- finished:       hours or credit used up, whatever comes next (renewal asked,
                  won't renew); not repeated in to_collect
- to_collect:     paid sub expiring in <=7d or overdue, no pending renewal (not
                  who won't renew or is already in to_remove)
- paid_suspended: access suspended yet sub still valid (reactivate likely failed)
- no_sub:         a 'user' account with no active subscription
- to_remove:      trial or plan over, still on Plex (same rule as the staff
                  reminder: removals.due)

ponytail: per-user O(n) scan with a couple of queries each. Fine for the small
user base this app targets; revisit with aggregate SQL only if it gets slow.
"""
from app.models import Plan, Role, SubscriptionStatus, local_date, utcnow
from app.services import invites as invites_svc
from app.services import meter
from app.services import subscriptions as sub_svc
from app.services import removals
from app.services import users as users_svc


def build_worklist(session, viewer) -> dict:
    users = users_svc.list_users_for(session, viewer)
    today = local_date(utcnow())
    pending, finished, to_collect, paid_suspended, no_sub = [], [], [], [], []
    to_remove = removals.due(session, users)
    leaving = {r["user"].id for r in to_remove}

    for u in users:
        if not u.is_active:
            continue
        # active OR expired: an overdue sub (flipped to `expired` by the daily
        # scan) still needs collecting — it must not fall into the "no_sub" bucket.
        sub = sub_svc.get_current_subscription(session, u.id)
        if sub is None:
            if u.role == Role.user:
                no_sub.append(u)
            continue
        plan = session.get(Plan, sub.plan_id)
        pend = sub_svc.get_pending_renewal(session, sub.id)
        days_left = (local_date(sub.expiry_at) - today).days if sub.expiry_at else None

        used_up = (meter.used_up(plan, sub) and u.plex_removed_at is None and u.id not in leaving)
        if used_up:
            finished.append({"user": u, "sub": sub, "plan": plan, "renewal": pend,
                             "days_left": days_left})

        if pend is not None:
            pending.append({"user": u, "sub": sub, "plan": plan,
                            "renewal": pend, "days_left": days_left})
        elif (
            not used_up and days_left is not None and days_left <= 7
            and plan and plan.is_paid and not plan.is_unlimited and not plan.is_trial
            and not sub.wont_renew and u.plex_removed_at is None and u.id not in leaving
        ):
            to_collect.append({"user": u, "sub": sub, "plan": plan,
                               "days_left": days_left})

        # Anomaly: money/time is valid but access is still off. Includes
        # unlimited/F&F subs (days_left is None = never expires) — a suspended
        # one is always an anomaly worth surfacing.
        if u.access_suspended and sub.status == SubscriptionStatus.active and (days_left is None or days_left >= 0):
            paid_suspended.append({"user": u, "sub": sub, "plan": plan})

    to_collect.sort(key=lambda x: x["days_left"])          # most overdue first
    finished.sort(key=lambda x: (x["sub"].expiry_at is None, x["sub"].expiry_at), reverse=True)  # latest first
    pending.sort(key=lambda x: (x["days_left"] if x["days_left"] is not None else 9999))
    return {"pending": pending, "finished": finished, "to_collect": to_collect,
            "paid_suspended": paid_suspended, "no_sub": no_sub,
            "to_remove": to_remove,
            "invites": invites_svc.pending_for(session, viewer)}

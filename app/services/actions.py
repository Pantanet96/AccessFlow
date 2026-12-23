"""What can be done to a person, whole: the change, what follows from it (access
on Plex and Overseerr) and its line in the activity log.

The pages and the API both call these, so an action means the same from either
side. Who may do it is checked by the caller.
"""
import json
import logging
import secrets
from datetime import date, datetime

from sqlmodel import Session

from app.config import get_settings
from app.models import (
    AppUser, Invite, InviteStatus, Plan, Renewal, Role, Subscription, SubscriptionStatus,
    local_date, local_noon, utcnow,
)
from app.services import access_service, audit, invites, plex_service
from app.services import subscriptions as sub_svc
from app.services import users as users_svc

log = logging.getLogger("pum.actions")


# ---- Money and time ----

def pay_renewal(session: Session, actor: AppUser, renewal: Renewal, causale: str,
                paid_at: datetime | None = None) -> bool:
    """Record the payment and give access back. False if the person is still
    suspended because Plex did not respond: the payment is recorded anyway."""
    sub_svc.mark_renewal_paid(session, renewal, causale=causale, paid_at=paid_at)
    sub = session.get(Subscription, renewal.subscription_id)
    target = session.get(AppUser, sub.user_id)
    # Someone who never lost access is synced again by the daily job.
    ok = target is None or access_service.reactivate(session, target) or not target.access_suspended
    audit.record(session, actor.id, "pay_renewal", "renewal", renewal.id, {"causale": causale})
    return ok


def set_plan(session: Session, actor: AppUser, target: AppUser, plan: Plan, *,
             trial_days: int | None = None, start: datetime | None = None,
             periods: int = 1) -> None:
    """First plan or change of plan. `start` counts for a first assignment, or
    from a trial / free plan to a paid one: that period is recorded as paid."""
    existing = sub_svc.get_current_subscription(session, target.id)
    if existing is None:
        new_sub = sub_svc.create_subscription(
            session, target, plan, trial_days=trial_days, start=start, periods=periods
        )
        # First paid setup is an up-front payment: log it as a paid renewal so it
        # shows in earnings/history (no-op for trial/F&F). Without this the
        # initial payment was invisible in the reports page.
        sub_svc.record_setup_payment(
            session, new_sub, plan, actor_id=actor.id,
            collected_by=target.manager_id, periods=periods,
        )
        action = "create_subscription"
    else:
        sub_svc.change_plan(
            session, existing, plan, trial_days=trial_days, start=start, periods=periods,
            actor_id=actor.id, collected_by=target.manager_id,
        )
        action = "change_plan"
    audit.record(session, actor.id, action, "app_user", target.id, {"plan": plan.slug})
    # Plan changed -> re-assert Overseerr permissions (trial = view-only, no
    # requests; paid/F&F = full). Best-effort, no-op when Overseerr is off.
    access_service.sync_overseerr_permissions(session, target)


def set_expiry(session: Session, actor: AppUser, sub: Subscription, day: date) -> None:
    """Sets the date only; access is enforced by the daily job and the
    suspend/reactivate buttons."""
    sub.expiry_at = local_noon(day)
    sub.wont_renew = False  # a new date is a new period
    if day >= local_date(utcnow()):
        # Moved back into the future: no longer overdue. The daily scan flips
        # it to expired again once the new date passes.
        sub.status = SubscriptionStatus.active
    session.add(sub)
    session.commit()
    audit.record(session, actor.id, "set_expiry", "subscription", sub.id,
                 {"expiry": day.isoformat()})


def set_wont_renew(session: Session, actor: AppUser, sub: Subscription, value: bool) -> None:
    if sub.wont_renew != value:
        sub_svc.set_wont_renew(session, sub, value)
        audit.record(session, actor.id, "wont_renew" if value else "wont_renew_undo",
                     "app_user", sub.user_id)


def extend_trial(session: Session, actor: AppUser, target: AppUser, sub: Subscription,
                 days: int) -> bool:
    """False if access could not be given back (Plex): the days are added anyway."""
    sub_svc.extend_trial(session, sub, days)
    audit.record(session, actor.id, "extend_trial", "subscription", sub.id, {"days": days})
    return not target.access_suspended or access_service.reactivate(session, target)


# ---- Access ----

def suspend(session: Session, actor: AppUser, target: AppUser) -> bool:
    if not access_service.suspend(session, target):
        return False
    audit.record(session, actor.id, "suspend_access", "app_user", target.id)
    return True


def reactivate(session: Session, actor: AppUser, target: AppUser) -> bool:
    sub = sub_svc.get_current_subscription(session, target.id)
    if sub is not None and sub.wont_renew and sub.status == SubscriptionStatus.expired:
        sub_svc.set_wont_renew(session, sub, False)  # back: collect again
    if not access_service.reactivate(session, target):
        return False
    audit.record(session, actor.id, "reactivate_access", "app_user", target.id)
    return True


def set_libraries(session: Session, actor: AppUser, target: AppUser, titles: list[str]) -> None:
    """`titles` can't be empty: that means "all of them" everywhere else (Plex
    included), so it would widen the access instead of taking it away."""
    if not titles:
        raise ValueError("At least one library")
    before = set(access_service.own_libraries(session, target))
    access_service.apply_libraries(session, target, titles)
    audit.record(session, actor.id, "set_libraries", "app_user", target.id,
                 {"given": sorted(set(titles) - before), "taken": sorted(before - set(titles))})


def remove_from_plex(session: Session, actor: AppUser, target: AppUser) -> bool:
    if not access_service.remove_from_plex(session, target):
        return False
    audit.record(session, actor.id, "remove_from_plex", "app_user", target.id)
    return True


def delete_user(session: Session, actor: AppUser, target: AppUser) -> None:
    """Remove from AccessFlow. users.OrphanError if they still manage somebody."""
    users_svc.soft_delete(session, target)
    if get_settings().plex_revoke_on_delete and target.plex_email:
        try:
            plex_service.remove_friend(target.plex_email)
        except Exception:  # noqa: BLE001 - revocation is best-effort
            log.warning("Plex removal failed for user %s", target.id, exc_info=True)
    # Always revoke Overseerr access on removal (best-effort, no-op if off).
    access_service.remove_from_overseerr(target)
    audit.record(session, actor.id, "delete_user", "app_user", target.id)


# ---- Invites ----

def invite(session: Session, actor: AppUser, *, email: str, real_name: str,
           role: Role = Role.user, manager_id: int | None = None, plan: Plan | None = None,
           trial_days: int | None = None, titles: list[str] | None = None) -> Invite:
    """Share on Plex and record the invite; the email is up to the caller.
    Raises whatever Plex raised: then nothing was recorded."""
    plex_service.invite_friend(email, sections=titles or None)
    row = Invite(
        email=email.strip(),
        real_name=real_name.strip(),
        intended_role=role,
        manager_id=manager_id,
        plan_id=plan.id if plan else None,
        trial_days=trial_days,
        libraries=json.dumps(titles) if titles else None,
        token=secrets.token_urlsafe(16),
        status=InviteStatus.pending,
        plex_invite_sent_at=utcnow(),
        expires_at=invites.new_expiry(),
        created_by=actor.id,
    )
    session.add(row)
    session.commit()
    audit.record(session, actor.id, "create_invite", "invite", row.id, {"email": email})
    return row


def withdraw_invite(session: Session, actor: AppUser, row: Invite) -> str | None:
    """Withdraw a still-pending invite. Returns Plex's error, if any: the invite
    is gone here anyway, but the share may still exist on plex.tv."""
    invite_id, email = row.id, row.email
    plex_error = None
    try:
        plex_service.cancel_invite(email)
    except plex_service.PlexShareNotFound:
        # Nothing left on plex.tv (withdrawn there already, or never created):
        # dropping the local row is the whole job.
        pass
    except Exception as exc:  # noqa: BLE001 - don't strand the invite here
        # Withdraw locally anyway, but say so: swallowing this is what let the
        # two sides drift apart.
        log.warning("Plex withdraw failed for %s", email, exc_info=True)
        plex_error = str(exc)
    session.delete(row)
    session.commit()
    detail = {"email": email}
    if plex_error:
        detail["plex_error"] = plex_error
    audit.record(session, actor.id, "delete_invite", "invite", invite_id, detail)
    return plex_error

"""What can be done to a person, whole: the change, what follows from it (access
on Plex and Overseerr) and its line in the activity log.

The pages and the API both call these, so an action means the same from either
side. Who may do it is checked by the caller.
"""
import json
import logging
import secrets
from datetime import date, datetime

from sqlmodel import Session, func, select

from app.models import (
    AppUser, Broadcast, Invite, InviteStatus, Label, NotificationLog, Plan, Renewal, Role,
    Subscription, SubscriptionStatus, UserNote, local_date, local_noon, utcnow,
)
from app.services import (
    access_service, audit, broadcast, gifts, invites, labels, meter, notifications, plex_service,
)
from app.services import subscriptions as sub_svc
from app.services import users as users_svc

log = logging.getLogger("pum.actions")

NOTE_MAX_LENGTH = 2000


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
    sub_svc.lock(session, sub)
    sub.expiry_at = local_noon(day)
    sub.wont_renew = False  # a new date is a new period
    # Used up hours stay used up, whatever the date.
    if day >= local_date(utcnow()) and not meter.used_up(session.get(Plan, sub.plan_id), sub):
        # Moved back into the future: no longer overdue. The daily scan flips
        # it to expired again once the new date passes.
        sub.status = SubscriptionStatus.active
        if sub.balance_step == meter.OVER:
            sub.balance_step, sub.finishing = 0, None
    session.add(sub)
    session.commit()
    audit.record(session, actor.id, "set_expiry", "subscription", sub.id,
                 {"expiry": day.isoformat()})


def set_balance(session: Session, actor: AppUser, target: AppUser, sub: Subscription,
                value: int) -> bool:
    """Correct what is left: seconds, or cents of credit. No payment is recorded.
    False if access could not be given back (Plex)."""
    plan = session.get(Plan, sub.plan_id)
    if not meter.counted(plan, sub) or value < 0:
        raise ValueError("This plan does not count hours or credit")
    unit = 1 if plan.metering == "hours" else meter.HOUR
    sub_svc.lock(session, sub)
    before, wanted = sub.balance // unit, value * unit
    if wanted > sub.balance:
        sub_svc.give_time(session, sub, units=wanted - sub.balance)
    else:
        sub.balance = wanted  # the next reading ends it, if nothing is left
        session.add(sub)
    session.commit()
    audit.record(session, actor.id, "set_balance", "subscription", sub.id,
                 {"kind": plan.metering, "from": before, "to": value})
    return _back_in(session, target, sub)


def set_rate(session: Session, actor: AppUser, sub: Subscription, cents: int | None) -> None:
    """Their own price per hour from now on; None = the plan's."""
    plan = session.get(Plan, sub.plan_id)
    if plan is None or plan.metering != "credit" or not (cents is None or 0 < cents <= meter.MAX_RATE_CENTS):
        raise ValueError("Only a credit plan has a price per hour")
    if cents == plan.rate_cents:
        cents = None
    if cents != sub.rate_cents:
        before, sub.rate_cents = sub.rate_cents, cents
        session.add(sub)
        session.commit()
        audit.record(session, actor.id, "set_rate", "subscription", sub.id,
                     {"from": before, "to": cents})


def give(session: Session, actor: AppUser, row: gifts.Row, reason: str = "") -> bool:
    """Time for free, as gifts.row() worked it out: no payment is recorded.
    False if access could not be given back (Plex): the time is there anyway."""
    if row.after is None:
        raise ValueError(row.why_not)
    was_over, gift, sub = gifts.ended(row.plan, row.sub), row.gift, row.sub
    sub_svc.give_time(session, sub, days=gift.days, units=gift.units())
    session.commit()
    given = {"days": gift.days, "hours": gift.hours, "credit_cents": gift.credit_cents}
    audit.record(session, actor.id, "gift", "app_user", row.user.id, {
        **{k: v for k, v in given.items() if v}, **({"reason": reason} if reason else {}),
        # For the preview of the message.
        "until": local_date(sub.expiry_at).isoformat() if sub.expiry_at else "",
        "balance": sub.balance})
    return not was_over or _back_in(session, row.user, sub)


def _back_in(session: Session, target: AppUser, sub: Subscription) -> bool:
    """Access again for who had lost it because their time was over."""
    if not target.access_suspended or meter.over(session.get(Plan, sub.plan_id), sub, utcnow()):
        return True
    return access_service.reactivate(session, target)


def set_wont_renew(session: Session, actor: AppUser, sub: Subscription, value: bool) -> None:
    if sub.wont_renew != value:
        sub_svc.set_wont_renew(session, sub, value)
        audit.record(session, actor.id, "wont_renew" if value else "wont_renew_undo",
                     "app_user", sub.user_id)


def extend_trial(session: Session, actor: AppUser, target: AppUser, sub: Subscription,
                 days: int, hours: int = 0) -> bool:
    """False if access could not be given back (Plex): the days are added anyway."""
    sub_svc.extend_trial(session, sub, days, hours)
    audit.record(session, actor.id, "extend_trial", "subscription", sub.id,
                 {"days": days, **({"hours": hours} if hours else {})})
    return not target.access_suspended or access_service.reactivate(session, target)


def create_renewal(session: Session, actor: AppUser, target: AppUser, sub: Subscription,
                   periods: int) -> Renewal:
    renewal = sub_svc.create_renewal(
        session, sub, actor_id=actor.id, collected_by=target.manager_id, periods=periods)
    audit.record(session, actor.id, "create_renewal", "subscription", sub.id,
                 {"periods": max(1, periods)})
    return renewal


def delete_renewal(session: Session, actor: AppUser, renewal: Renewal) -> None:
    renewal_id = renewal.id
    session.delete(renewal)
    session.commit()
    audit.record(session, actor.id, "delete_renewal", "renewal", renewal_id)


def remind(session: Session, actor: AppUser, sub: Subscription) -> int:
    """Send the expiry reminder now. Returns the messages sent."""
    sent = notifications.notify_expiry_manual(session, sub)
    audit.record(session, actor.id, "send_reminder", "subscription", sub.id, {"sent": sent})
    return sent


# ---- Notes and labels ----

def add_note(session: Session, actor: AppUser, target: AppUser, text: str) -> UserNote | None:
    text = text.replace("\r\n", "\n").strip()[:NOTE_MAX_LENGTH]
    if not text:
        return None
    note = UserNote(user_id=target.id, author_id=actor.id, text=text)
    session.add(note)
    session.commit()
    # What it says stays out of the activity log.
    audit.record(session, actor.id, "add_note", "app_user", target.id)
    return note


def delete_note(session: Session, actor: AppUser, note: UserNote) -> None:
    user_id = note.user_id
    session.delete(note)
    session.commit()
    audit.record(session, actor.id, "delete_note", "app_user", user_id)


def add_label(session: Session, actor: AppUser, target: AppUser, name: str) -> None:
    if labels.add(session, [target], name):
        audit.record(session, actor.id, "add_label", "app_user", target.id,
                     {"label": labels.clean_name(name)})


def remove_label(session: Session, actor: AppUser, target: AppUser, label: Label | None) -> None:
    name = label.name if label else ""
    if labels.remove(session, [target], label):
        audit.record(session, actor.id, "remove_label", "app_user", target.id, {"label": name})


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


class PlexDown(Exception):
    """Plex refused or did not respond: nothing was done."""


def delete_user(session: Session, actor: AppUser, target: AppUser, *, off_plex: bool) -> None:
    """Remove from AccessFlow, and from the Plex server with `off_plex` (or
    PlexDown). users.OrphanError if they still manage somebody."""
    users_svc.check_not_managing(session, target)
    # Off Plex first: once deleted nobody sees any more that they are still there.
    off_plex = off_plex and target.on_plex
    if off_plex and not remove_from_plex(session, actor, target):
        raise PlexDown()
    users_svc.soft_delete(session, target)
    # Always revoke Overseerr access on removal (best-effort, no-op if off).
    if not off_plex:  # that one did it already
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


# ---- Broadcast ----

def send_broadcast(session: Session, actor: AppUser, message: str, subject: str,
                   audience: broadcast.Audience, token: str) -> dict:
    """{recipients, sent, failed}. IntegrityError if `token` was already used."""
    recipients = len(broadcast.recipients(session, audience))
    sent = broadcast.broadcast(session, message, subject=subject, audience=audience, token=token)
    record = session.exec(select(Broadcast).where(Broadcast.token == token)).one()
    failed = session.exec(
        select(func.count()).select_from(NotificationLog)
        .where(NotificationLog.broadcast_id == record.id)
        .where(NotificationLog.status == "failed")
    ).one()
    result = {"recipients": recipients, "sent": sent, "failed": failed}
    audit.record(session, actor.id, "broadcast", detail={
        **result, "roles": [r.value for r in audience.roles], "states": audience.states,
        "plans": audience.plans, "managers": audience.managers, "labels": audience.labels,
    })
    return result

"""Orchestrates access state across Plex + Overseerr.

State mirrors AccessFlow:
- active   -> Plex libraries shared,   Overseerr permissions restored
- suspended-> Plex libraries removed,  Overseerr permissions = 0 (history kept)
- removed  -> removeFriend on Plex,    Overseerr user deleted
External calls are best-effort: failures are swallowed so one outage doesn't
break the flow (use the Sync action / next reconcile to retry).
"""
import json
import logging
from datetime import datetime, timedelta

from sqlmodel import Session, select

from app import runtime_config
from app.models import AppUser, Plan, TempLibrary, local_date, utcnow
from app.services import (
    audit, job_runs, meter, overseerr_service, plex_service, settings_store,
)
from app.services.subscriptions import (
    create_subscription, friends_plan, get_current_subscription,
)

log = logging.getLogger("pum.access")

# Trial users may browse Overseerr but never request: permission 0 = login +
# view only. ponytail: hard-coded; promote to an `overseerr_trial_permissions`
# setting if a trial should ever be allowed to vote / create issues.
TRIAL_OV_PERMISSIONS = 0


def _parse(raw: str | None) -> list[str] | None:
    if not raw:
        return None
    try:
        value = json.loads(raw)
        return value if isinstance(value, list) else None
    except (ValueError, TypeError):
        return None


def libraries_for(session: Session, user: AppUser) -> list[str]:
    """What Plex must share: the normal libraries plus the temporary ones.
    Empty = all of them, and then there is nothing to add."""
    own = own_libraries(session, user)
    if not own:
        return own
    return own + [t.title for t in temporary(session, user.id) if t.title not in own]


def temporary(session: Session, user_id: int) -> list[TempLibrary]:
    """The user's temporary libraries still running, first to end first."""
    return list(session.exec(
        select(TempLibrary).where(TempLibrary.user_id == user_id)
        .where(TempLibrary.until >= local_date(utcnow()))
        .order_by(TempLibrary.until, TempLibrary.title)
    ).all())


def own_libraries(session: Session, user: AppUser) -> list[str]:
    """The normal ones: user override -> current plan's libraries -> global default.

    Current, not active: in the grace period the sub is already `expired`, and
    an active-only lookup fell through to the (often wider) global default."""
    user_libs = _parse(user.shared_libraries)
    if user_libs is not None:
        return user_libs
    return plan_libraries(session, user)


def plan_libraries(session: Session, user: AppUser) -> list[str]:
    """What the user would have without their own list: current plan's
    libraries -> global default. Empty = never chosen, i.e. all of them."""
    sub = get_current_subscription(session, user.id)
    return libraries_of_plan(session.get(Plan, sub.plan_id) if sub is not None else None)


def libraries_of_plan(plan: Plan | None) -> list[str]:
    """The plan's own list, else the global default. Empty = all of them."""
    libs = _parse(plan.libraries) if plan else None
    return libs if libs is not None else runtime_config.plex_default_sections()


def _safe(fn, *args, **kwargs):
    try:
        fn(*args, **kwargs)
        return True
    except Exception as exc:  # noqa: BLE001
        log.warning("access action failed: %s", exc)
        return False


# ---- Overseerr helpers ----

def _ov_disable(session: Session, user: AppUser) -> None:
    if not overseerr_service.enabled() or not user.plex_account_id:
        return
    try:
        ou = overseerr_service.find_user(plex_id=user.plex_account_id, email=user.plex_email)
    except Exception as exc:  # noqa: BLE001
        log.warning("overseerr find failed: %s", exc)
        job_runs.report("overseerr_failed", job_runs.describe(exc))
        return
    if not ou:
        return
    current = ou.get("permissions") or 0
    if current and current != 0:
        user.overseerr_prev_permissions = current
        session.add(user)
        session.commit()
    _safe(overseerr_service.set_permissions, ou["id"], 0)


def _desired_ov_permissions(session: Session, user: AppUser) -> int:
    """Overseerr permission bitmask the user should hold, decided by their
    current plan (overdue included, or an expired trial in grace would get full
    request rights): a trial is view-only (no requests); everyone else gets
    their saved permissions, or the configured default."""
    sub = get_current_subscription(session, user.id)
    if sub is not None:
        plan = session.get(Plan, sub.plan_id)
        if plan is not None and plan.is_trial:
            return TRIAL_OV_PERMISSIONS
    return (
        user.overseerr_prev_permissions
        or runtime_config.overseerr_config()["default_permissions"]
    )


def _ov_enable(session: Session, user: AppUser) -> None:
    if not overseerr_service.enabled() or not user.plex_account_id:
        return
    try:
        ou = overseerr_service.find_user(plex_id=user.plex_account_id, email=user.plex_email)
    except Exception as exc:  # noqa: BLE001
        log.warning("overseerr find failed: %s", exc)
        job_runs.report("overseerr_failed", job_runs.describe(exc))
        return
    if not ou:
        return
    _safe(overseerr_service.set_permissions, ou["id"], _desired_ov_permissions(session, user))


def _ov_delete(user: AppUser) -> None:
    if not overseerr_service.enabled() or not user.plex_account_id:
        return
    try:
        ou = overseerr_service.find_user(plex_id=user.plex_account_id, email=user.plex_email)
    except Exception as exc:  # noqa: BLE001
        log.warning("overseerr find failed: %s", exc)
        job_runs.report("overseerr_failed", job_runs.describe(exc))
        return
    if ou:
        _safe(overseerr_service.delete_user, ou["id"])


# ---- Public actions ----

def suspend(session: Session, user: AppUser) -> bool:
    """Revoke access. False if Plex could not be reached: the user is then left
    unsuspended so reconcile_all retries tomorrow (reconcile and resync skip
    suspended users, so flagging first meant a failed unshare stuck forever)."""
    if user.plex_email and not _safe(plex_service.unshare, user.plex_email):
        _ov_disable(session, user)
        return False
    user.access_suspended = True
    session.add(user)
    session.commit()
    _ov_disable(session, user)
    return True


def reactivate(session: Session, user: AppUser) -> bool:
    """Give access back. False if Plex could not be reached: a suspended user
    then stays suspended, so the pages keep saying it and it can be tried again
    (flagging first left them "active" without a single library)."""
    if user.plex_email and not _safe(
        plex_service.share, user.plex_email, libraries_for(session, user)
    ):
        if not user.access_suspended:
            _ov_enable(session, user)
        return False
    user.access_suspended = False
    user.plex_removed_at = None  # share() re-invited a removed user
    session.add(user)
    session.commit()
    _ov_enable(session, user)
    return True


def sync_overseerr_permissions(session: Session, user: AppUser) -> None:
    """Re-assert the user's Overseerr permissions from their plan (trial =
    view-only). Best-effort; skips suspended users (they stay at 0) and no-ops
    when Overseerr is off or the user isn't in Overseerr yet."""
    if user.access_suspended:
        return
    _ov_enable(session, user)


def add_to_friends(session: Session, user: AppUser, actor_id: int | None) -> bool:
    """Put a user without a subscription on the Family & Friends plan: free
    access with no expiry. False if they have one already (a late click must
    not replace a paid plan) or the plan was removed."""
    plan = friends_plan(session)
    if plan is None or get_current_subscription(session, user.id) is not None:
        return False
    create_subscription(session, user, plan)
    audit.record(session, actor_id, "create_subscription", "app_user", user.id,
                 {"plan": plan.slug})
    if user.access_suspended:
        reactivate(session, user)
    else:
        sync_overseerr_permissions(session, user)
    return True


def remove_from_plex(session: Session, user: AppUser) -> bool:
    """False if Plex refused or did not respond: nothing changed, try again."""
    if user.plex_email and not _safe(plex_service.remove_friend, user.plex_email):
        return False
    # Also suspend: resync_libraries / reconcile_all skip suspended users only,
    # so an active flag would re-invite the user on the next daily run.
    # "Reactivate access" is the way back (share() re-invites).
    user.access_suspended = True
    user.plex_removed_at = utcnow()
    session.add(user)
    session.commit()
    _ov_delete(user)
    return True


def grant_overseerr(session: Session, user: AppUser) -> None:
    """Ensure the user exists in Overseerr and holds their plan's permissions
    (trial = view-only, paid/F&F = full). Called on invite-accept / activation so
    a new user can use Overseerr immediately. Best-effort; no-op when Overseerr is
    off or the user has no Plex account id yet."""
    if not overseerr_service.enabled() or not user.plex_account_id:
        return
    _safe(overseerr_service.import_from_plex, [user.plex_account_id])
    _ov_enable(session, user)


def remove_from_overseerr(user: AppUser) -> None:
    """Delete the user from Overseerr, revoking all access. Called when a user is
    removed from AccessFlow. Best-effort; no-op when Overseerr is off."""
    _ov_delete(user)


def set_libraries(session: Session, user: AppUser, titles: list[str]) -> None:
    """Store the user's own list. The same libraries as the plan means no list
    of their own: they keep following the plan when it changes. A temporary
    library given for good is no longer temporary."""
    plan = plan_libraries(session, user)
    same = bool(plan) and set(plan) == set(titles)
    user.shared_libraries = None if same else json.dumps(titles)
    session.add(user)
    for t in temporary(session, user.id):
        if t.title in titles:
            session.delete(t)
    session.commit()


def share_libraries(session: Session, user: AppUser) -> None:
    """Best-effort: the daily sync retries what Plex did not take."""
    if user.is_active and not user.access_suspended and user.plex_email:
        _safe(plex_service.share, user.plex_email, libraries_for(session, user))


def apply_libraries(session: Session, user: AppUser, titles: list[str]) -> None:
    set_libraries(session, user, titles)
    share_libraries(session, user)


def library_drift(session: Session) -> dict:
    """Warn-only diff between the live Plex libraries and what the app references.

    Returns {"new_on_plex": [...], "stale_refs": [...]} — empty dict when there's
    nothing to report or Plex is unreachable. `new_on_plex` = libraries that exist
    on Plex but no default/plan/override shares yet (you added them on Plex — add
    them to a plan/default if you want them shared). `stale_refs` = titles still
    referenced in config that no longer exist on Plex (you removed/renamed them).
    Never changes any share — the admin decides.
    """
    try:
        live = {s["title"] for s in plex_service.list_sections()}
    except Exception as exc:  # noqa: BLE001  (Plex off / unreachable)
        log.debug("library_drift skipped: %s", exc)
        return {}
    referenced: set[str] = set(runtime_config.plex_default_sections())
    for plan in session.exec(select(Plan)).all():
        referenced |= set(_parse(plan.libraries) or [])
    for u in session.exec(select(AppUser).where(AppUser.is_active.is_(True))).all():
        referenced |= set(_parse(u.shared_libraries) or [])
    referenced |= set(session.exec(select(TempLibrary.title)).all())
    # Only flag "new" libraries when SOME explicit config exists; with nothing
    # configured everything is the implicit "all", so there's nothing to add.
    new_on_plex = sorted(live - referenced) if referenced else []
    stale_refs = sorted(referenced - live)
    if not new_on_plex and not stale_refs:
        return {}
    return {"new_on_plex": new_on_plex, "stale_refs": stale_refs}


def prune_stale_refs(session: Session, live: set[str]) -> int:
    """Drop config references to libraries that no longer exist on Plex (global
    default + every plan + every user override). Clears the library_drift warning.

    Behaviour-preserving: share()/invite already ignore dead titles, so removing
    them changes no real access.
    ponytail: if pruning empties the *global default*, new invites then share ALL
    libraries — re-pick a restricted default in Settings if that matters.
    """
    removed = 0

    def _clean(libs: list[str] | None) -> tuple[list[str], int] | None:
        if libs is None:
            return None
        kept = [t for t in libs if t in live]
        return (kept, len(libs) - len(kept)) if len(kept) != len(libs) else None

    res = _clean(runtime_config.plex_default_sections())
    if res is not None:
        settings_store.set_value(session, "plex_default_sections", json.dumps(res[0]))
        removed += res[1]
    for plan in session.exec(select(Plan)).all():
        res = _clean(_parse(plan.libraries))
        if res is not None:
            plan.libraries = json.dumps(res[0])
            session.add(plan)
            removed += res[1]
    for u in session.exec(select(AppUser)).all():
        res = _clean(_parse(u.shared_libraries))
        if res is not None:
            u.shared_libraries = json.dumps(res[0])
            session.add(u)
            removed += res[1]
    for t in session.exec(select(TempLibrary)).all():
        if t.title not in live:
            session.delete(t)
            removed += 1
    if removed:
        session.commit()
    return removed


def resync_libraries(session: Session, *, only_user_id: int | None = None) -> dict:
    """Re-apply each managed user's *configured* libraries to Plex, so a change to
    a plan/default/override propagates without a manual reactivation. Also prunes
    config references to libraries deleted on Plex (clears the drift warning).

    Users on the implicit "all" (no explicit library list) are left untouched —
    we never auto-share newly added Plex libraries (warn-only, see library_drift).
    Dead titles are dropped. Best-effort; no-op when Plex is unreachable.
    Returns {"updated", "skipped", "pruned"}.
    """
    try:
        live = {s["title"] for s in plex_service.list_sections()}
    except plex_service.PlexNotConnected:
        return {"updated": 0, "skipped": 0, "pruned": 0}
    except Exception as exc:  # noqa: BLE001
        job_runs.report("sync_unreachable", job_runs.describe(exc))
        log.debug("resync_libraries skipped: %s", exc)
        return {"updated": 0, "skipped": 0, "pruned": 0}
    pruned = prune_stale_refs(session, live)
    stmt = select(AppUser).where(AppUser.is_active.is_(True))
    if only_user_id is not None:
        stmt = stmt.where(AppUser.id == only_user_id)
    updated = skipped = 0
    for u in session.exec(stmt).all():
        if u.access_suspended or not u.plex_email or plex_service.is_owner(u.plex_email):
            skipped += 1
            continue
        desired = [t for t in libraries_for(session, u) if t in live]
        if not desired:  # empty config (=all) or all titles stale -> leave alone
            skipped += 1
            continue
        try:
            current = set(plex_service.get_user_sections(u.plex_email))
        except Exception:  # noqa: BLE001
            current = None
        if current is not None and set(desired) == current:
            skipped += 1
            continue
        if _safe(plex_service.share, u.plex_email, desired):
            updated += 1
        else:
            job_runs.report("share_failed", u.real_name)
            skipped += 1
    return {"updated": updated, "skipped": skipped, "pruned": pruned}


def reconcile_all(session: Session, now: datetime | None = None) -> int:
    """Auto-suspend users whose subscription expired beyond their grace_days."""
    now = now or utcnow()
    users = session.exec(
        select(AppUser).where(AppUser.is_active.is_(True))
    ).all()
    suspended = 0
    for user in users:
        if user.access_suspended or not user.plex_email:
            continue
        # active OR expired: run_expiry_scan flips a just-lapsed sub to `expired`
        # the same day, so an active-only lookup would never see it here and the
        # user would keep full access forever. See get_current_subscription.
        sub = get_current_subscription(session, user.id)
        if sub is None:
            continue
        plan = session.get(Plan, sub.plan_id)
        # Keep trial users view-only in Overseerr: they may have picked up
        # request permissions on their first Overseerr login, so re-assert daily.
        # ponytail: O(trial users) API calls/day, fine for a personal server.
        if plan is not None and plan.is_trial:
            _ov_enable(session, user)
        if plan is not None and plan.metering:
            # Hours and credit are paid beforehand, without a grace, and the
            # plan says what happens at the end (streams.py, every minute).
            # Here in case it could not then.
            if not plan.cut_sharing or sub.finishing or not meter.over(plan, sub, now):
                continue
        elif sub.expiry_at is None:
            continue
        # The grace is time to pay: none for who said they won't renew.
        grace = 0 if sub.wont_renew else user.grace_days
        # Whole days: access lasts through the expiry day (plus the grace),
        # whatever the hour stored with it.
        if (plan is not None and plan.metering) or (
                local_date(now) > local_date(sub.expiry_at) + timedelta(days=grace)):
            if suspend(session, user):
                suspended += 1
                audit.record(session, None, "suspend_access", "app_user", user.id)
            else:
                job_runs.report("suspend_failed", user.real_name)
    return suspended

"""User administration routes (list, manager, role, soft-delete)."""
from fastapi import APIRouter, BackgroundTasks, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlmodel import Session

from app.auth.deps import require_capability, require_role, require_user
from app.db import get_session
from app.i18n import gettext as _
from app.models import AppUser, Role
from app.permissions import Capability, has_capability
from app.services import (
    access_service, audit, labels, notifications, plex_import, plex_service, push,
    subscriptions, users as users_svc,
)
from app.services.broadcast import channels
from app.services.user_status import kpi_counts, user_state
from app.security import safe_next_url
from app.services.plex_service import PlexNotConnected
from app.templating import templates

router = APIRouter()


def _next_redirect(next_url: str, default: str = "/users") -> RedirectResponse:
    return RedirectResponse(safe_next_url(next_url, default), status_code=303)


def _remindable(user: AppUser, info: dict | None, push_ids: set[int]) -> bool:
    """A reminder needs an expiry date, a channel to arrive on and somebody who
    may still renew."""
    return bool(info and info["expiry"] and not info["wont_renew"]
                and channels(user, push_ids))


def _render_list(request, viewer, session, error=None, message=None,
                 stale=None, status_code=200):
    user_rows = users_svc.list_users_for(session, viewer)
    sub_info, plans_in_use = users_svc.subscription_info(session, [u.id for u in user_rows])
    candidates = (
        users_svc.manager_candidates(session)
        if viewer.role in (Role.superadmin, Role.admin)
        else []
    )
    managers_by_id = {c.id: c.real_name for c in users_svc.manager_candidates(session)}
    is_admin = viewer.role in (Role.superadmin, Role.admin)
    needs_sub = (
        plex_import.users_without_active_subscription(session) if is_admin else []
    )
    can_add_friends = (
        has_capability(viewer, Capability.change_plan_any)
        and subscriptions.friends_plan(session) is not None
    )
    user_labels = labels.for_viewer(session, viewer)
    # Warn-only: libraries added/removed on Plex vs what the app shares.
    lib_drift = access_service.library_drift(session) if is_admin else {}
    states = {u.id: user_state(u, sub_info.get(u.id)) for u in user_rows}
    push_ids = push.reachable(session)
    kpis = kpi_counts([states[u.id] for u in user_rows], [u.role for u in user_rows])
    return templates.TemplateResponse(
        request,
        "users/list.html",
        {
            "current_user": viewer,
            "users": user_rows,
            "candidates": candidates,
            "managers_by_id": managers_by_id,
            "roles": [r for r in Role if r != Role.superadmin],
            "can_manage_roles": viewer.role == Role.superadmin,
            "can_assign_manager": is_admin,
            "can_delete": is_admin,
            "can_import": is_admin,
            "can_rename": viewer.role != Role.user,
            "needs_sub": needs_sub,
            "lib_drift": lib_drift,
            "sub_info": sub_info,
            "states": states,
            "kpis": kpis,
            # Bulk actions: who can be ticked, and who a reminder would reach.
            "selectable": {u.id for u in user_rows
                           if u.is_active and users_svc.can_manage_user(viewer, u)},
            "remindable": {u.id for u in user_rows 
                           if _remindable(u, sub_info.get(u.id), push_ids)},
            # Managers of the users this viewer sees (a moderator: just them).
            "manager_count": len({u.manager_id for u in user_rows if u.manager_id}),
            "user_labels": user_labels,
            "labels": labels.distinct(user_labels),
            "can_add_friends": can_add_friends,
            "friendable": {u.id for u in needs_sub} if can_add_friends else set(),
            "plans_in_use": plans_in_use,
            "stale": stale or [],
            "error": error,
            "message": message,
        },
        status_code=status_code,
    )


@router.get("/users", response_class=HTMLResponse)
def users_list(
    request: Request,
    done: str = "",
    n: int = 0,
    viewer: AppUser = Depends(require_user),
    session: Session = Depends(get_session),
):
    if viewer.role == Role.user:
        return RedirectResponse("/profile", status_code=303)
    message = {
        "remind": _("Reminders on their way (users: %(n)d). "
                    "The outcome is in the sent notifications."),
        "manager": _("Manager updated (users: %(n)d)."),
        "label": _("Label updated (users: %(n)d)."),
        "friends": _("Now in Friends and family (users: %(n)d)."),
    }.get(done)
    return _render_list(request, viewer, session, message=message and message % {"n": n})


@router.post("/users/bulk/{action}")
def bulk_action(
    action: str,
    background: BackgroundTasks,
    ids: list[int] = Form([]),
    manager_id: str = Form(""),
    label: str = Form(""),
    mode: str = Form("add"),
    actor: AppUser = Depends(require_user),
    session: Session = Depends(get_session),
):
    """One action on the users ticked in the list. Same rules as the single
    one: whoever the actor can't manage is skipped, whatever the form says."""
    wanted = set(ids)
    targets = [
        u for u in users_svc.list_users_for(session, actor)
        if u.id in wanted and u.is_active and users_svc.can_manage_user(actor, u)
    ]
    if action == "remind" and has_capability(actor, Capability.renew_subscription):
        info, _plans = users_svc.subscription_info(session, [u.id for u in targets])
        push_ids = push.reachable(session)
        targets = [u for u in targets if _remindable(u, info.get(u.id), push_ids)]
        # After the response: dozens of messages would hold the page for minutes.
        background.add_task(
            notifications.send_bulk_reminders, [u.id for u in targets], actor.id)
    elif action == "manager" and actor.role in (Role.superadmin, Role.admin):
        new_id = int(manager_id) if manager_id.isdigit() else None
        valid = {c.id for c in users_svc.manager_candidates(session)}
        if new_id not in valid and manager_id != "none":
            return RedirectResponse("/users", status_code=303)
        targets = [u for u in targets if u.id != new_id and u.manager_id != new_id]
        for u in targets:
            users_svc.assign_manager(session, u, new_id)
            audit.record(session, actor.id, "assign_manager", "app_user", u.id,
                         {"manager_id": new_id})
    elif action == "label" and actor.role != Role.user:
        if mode == "remove":
            found = labels.find(session, label)
            name = found.name if found else ""
            targets = labels.remove(session, targets, found)
        else:
            name = labels.clean_name(label)
            targets = labels.add(session, targets, label)
        for u in targets:
            audit.record(session, actor.id,
                         "remove_label" if mode == "remove" else "add_label",
                         "app_user", u.id, {"label": name})
    elif action == "friends" and has_capability(actor, Capability.change_plan_any):
        targets = [u for u in targets if u.role == Role.user
                   and access_service.add_to_friends(session, u, actor.id)]
    else:
        return RedirectResponse("/users", status_code=303)
    return RedirectResponse(f"/users?done={action}&n={len(targets)}", status_code=303)


@router.post("/users/import-plex", response_class=HTMLResponse)
def import_plex_users(
    request: Request,
    actor: AppUser = Depends(require_capability(Capability.invite_user)),
    session: Session = Depends(get_session),
):
    try:
        result = plex_import.import_plex_users(session)
    except PlexNotConnected:
        return _render_list(
            request, actor, session, error=_("Plex is not connected."), status_code=400
        )
    audit.record(session, actor.id, "import_plex_users", detail=result)
    msg = _("Imported %(c)d user(s), skipped %(s)d existing.") % {
        "c": result["created"],
        "s": result["skipped"],
    }
    if result.get("activated"):
        msg += " " + _("Activated %(a)d pending invite(s).") % {"a": result["activated"]}
    return _render_list(
        request,
        actor,
        session,
        message=msg,
        stale=result.get("stale"),
    )


@router.post("/users/resync-libraries", response_class=HTMLResponse)
def resync_libraries(
    request: Request,
    actor: AppUser = Depends(require_capability(Capability.invite_user)),
    session: Session = Depends(get_session),
):
    """Re-apply each managed user's configured libraries to Plex now (manual
    counterpart of the daily job). Never auto-shares newly added libraries."""
    try:
        plex_service.list_sections(force=True)  # refresh before diffing/applying
        result = access_service.resync_libraries(session)
    except PlexNotConnected:
        return _render_list(
            request, actor, session, error=_("Plex is not connected."), status_code=400
        )
    audit.record(session, actor.id, "resync_libraries", detail=result)
    return _render_list(
        request,
        actor,
        session,
        message=_(
            "Libraries synced: %(u)d updated, %(s)d unchanged, %(p)d stale refs removed."
        )
        % {"u": result["updated"], "s": result["skipped"], "p": result["pruned"]},
    )


@router.post("/users/{user_id}/manager")
def set_manager(
    user_id: int,
    manager_id: str = Form(""),
    next: str = Form("/users"),
    actor: AppUser = Depends(require_role(Role.superadmin, Role.admin)),
    session: Session = Depends(get_session),
):
    target = session.get(AppUser, user_id)
    if target is None or not users_svc.can_manage_user(actor, target):
        return _next_redirect(next)
    mid = int(manager_id) if manager_id.isdigit() else None
    if mid is not None:
        valid_ids = {c.id for c in users_svc.manager_candidates(session)}
        if mid not in valid_ids or mid == target.id:
            mid = target.manager_id  # ignore invalid choice
    users_svc.assign_manager(session, target, mid)
    audit.record(
        session, actor.id, "assign_manager", "app_user", user_id, {"manager_id": mid}
    )
    return _next_redirect(next)


@router.post("/users/{user_id}/name")
def set_name(
    user_id: int,
    real_name: str = Form(""),
    next: str = Form("/users"),
    actor: AppUser = Depends(require_user),
    session: Session = Depends(get_session),
):
    if actor.role == Role.user:
        return _next_redirect(next)
    target = session.get(AppUser, user_id)
    # Same hierarchy as every other mutation: act only on someone strictly below
    # you (moderators scoped to their own users) — never a peer or the superadmin.
    if target is None or not users_svc.can_manage_user(actor, target):
        return _next_redirect(next)
    users_svc.rename(session, target, real_name)
    audit.record(
        session, actor.id, "rename_user", "app_user", user_id,
        {"name": target.real_name},
    )
    return _next_redirect(next)


@router.post("/users/{user_id}/role")
def set_role(
    request: Request,
    user_id: int,
    role: str = Form(...),
    next: str = Form("/users"),
    actor: AppUser = Depends(require_capability(Capability.manage_roles)),
    session: Session = Depends(get_session),
):
    target = session.get(AppUser, user_id)
    # Cannot change the role of yourself, a peer, or a superior (hierarchy);
    # cannot touch a superadmin nor promote anyone to superadmin.
    if (
        target is None
        or target.role == Role.superadmin
        or not users_svc.can_manage_user(actor, target)
    ):
        return _next_redirect(next)
    try:
        new_role = Role(role)
    except ValueError:
        return _next_redirect(next)
    # No promoting at or above the actor's own rank (e.g. an admin minting an
    # admin); superadmin can never be granted via this route.
    from app.permissions import outranks

    if new_role == Role.superadmin or not outranks(actor.role, new_role):
        return _next_redirect(next)
    try:
        users_svc.change_role(session, target, new_role)
    except users_svc.OrphanError:
        return _render_list(
            request,
            actor,
            session,
            error=_(
                "Cannot demote a manager with assigned users. Reassign them first."
            ),
            status_code=400,
        )
    audit.record(
        session, actor.id, "change_role", "app_user", user_id, {"role": new_role.value}
    )
    return _next_redirect(next)


@router.post("/users/{user_id}/delete")
def delete_user(
    request: Request,
    user_id: int,
    next: str = Form("/users"),
    remove_plex: bool = Form(False),
    actor: AppUser = Depends(require_capability(Capability.delete_user)),
    session: Session = Depends(get_session),
):
    target = session.get(AppUser, user_id)
    # Hierarchy: delete only someone strictly below you. Never the superadmin,
    # never yourself, never a peer (e.g. an admin deleting another admin).
    if (
        target is None
        or target.role == Role.superadmin
        or target.id == actor.id
        or not users_svc.can_manage_user(actor, target)
    ):
        return _next_redirect(next)
    # Off Plex first: once deleted nobody sees any more that they are still there.
    off_plex = False
    try:
        users_svc.check_not_managing(session, target)
        if remove_plex and target.on_plex:
            if not access_service.remove_from_plex(session, target):
                return _render_list(
                    request, actor, session, status_code=503,
                    error=_("Plex did not respond, so %(name)s was not deleted. Try again, or delete "
                            "without removing from Plex.") % {"name": target.real_name},
                )
            audit.record(session, actor.id, "remove_from_plex", "app_user", user_id)
            off_plex = True
        users_svc.soft_delete(session, target)
    except users_svc.OrphanError:
        return _render_list(
            request,
            actor,
            session,
            error=_(
                "Cannot delete a manager with assigned users. Reassign them first."
            ),
            status_code=400,
        )
    # Always revoke Overseerr access on removal (best-effort, no-op if off).
    if not off_plex:  # that one did it already
        access_service.remove_from_overseerr(target)
    audit.record(session, actor.id, "delete_user", "app_user", user_id)
    return _next_redirect(next)

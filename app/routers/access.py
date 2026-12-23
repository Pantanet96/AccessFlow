"""Access lifecycle actions: suspend / reactivate / remove-from-plex / grace / libraries."""
from datetime import date

from fastapi import APIRouter, BackgroundTasks, Depends, Form, HTTPException, status
from fastapi.responses import RedirectResponse
from sqlmodel import Session

from app.auth.deps import require_role
from app.db import get_session
from app.models import AppUser, Role, SubscriptionStatus, local_date, utcnow
from app.services import (
    access_service, audit, notifications, plex_service, removals, subscriptions, temp_access,
)
from app.services import users as users_svc

router = APIRouter()

# can_manage_user scopes the target too; this refuses plain users up front.
_staff = require_role(Role.superadmin, Role.admin, Role.moderator)


def _redirect(user_id: int) -> RedirectResponse:
    return RedirectResponse(
        f"/users/{user_id}/subscription", status_code=status.HTTP_303_SEE_OTHER
    )


def _managed_target(session: Session, viewer: AppUser, user_id: int) -> AppUser:
    target = session.get(AppUser, user_id)
    if target is None:
        raise HTTPException(status_code=404)
    if not users_svc.can_manage_user(viewer, target):
        raise HTTPException(status_code=403)
    return target


@router.post("/users/{user_id}/suspend")
def suspend(
    user_id: int,
    viewer: AppUser = Depends(_staff),
    session: Session = Depends(get_session),
):
    target = _managed_target(session, viewer, user_id)
    if not access_service.suspend(session, target):
        return RedirectResponse(
            f"/users/{target.id}/subscription?suspend_failed=1",
            status_code=status.HTTP_303_SEE_OTHER,
        )
    audit.record(session, viewer.id, "suspend_access", "app_user", user_id)
    return _redirect(user_id)


@router.post("/users/{user_id}/reactivate")
def reactivate(
    user_id: int,
    viewer: AppUser = Depends(_staff),
    session: Session = Depends(get_session),
):
    target = _managed_target(session, viewer, user_id)
    sub = subscriptions.get_current_subscription(session, target.id)
    if sub is not None and sub.wont_renew and sub.status == SubscriptionStatus.expired:
        subscriptions.set_wont_renew(session, sub, False)  # back: collect again
    if not access_service.reactivate(session, target):
        return RedirectResponse(
            f"/users/{target.id}/subscription?reactivate_failed=1",
            status_code=status.HTTP_303_SEE_OTHER,
        )
    audit.record(session, viewer.id, "reactivate_access", "app_user", user_id)
    return _redirect(user_id)


@router.post("/users/{user_id}/grace")
def set_grace(
    user_id: int,
    grace_days: str = Form("0"),
    viewer: AppUser = Depends(_staff),
    session: Session = Depends(get_session),
):
    target = _managed_target(session, viewer, user_id)
    days = int(grace_days) if grace_days.isdigit() else 0
    target.grace_days = max(0, min(15, days))
    session.add(target)
    session.commit()
    audit.record(
        session, viewer.id, "set_grace", "app_user", user_id, {"grace_days": target.grace_days}
    )
    return _redirect(user_id)


@router.post("/users/{user_id}/remove-plex")
def remove_plex(
    user_id: int,
    viewer: AppUser = Depends(require_role(Role.superadmin, Role.admin)),
    session: Session = Depends(get_session),
):
    target = _managed_target(session, viewer, user_id)
    if not access_service.remove_from_plex(session, target):
        return RedirectResponse(
            f"/users/{target.id}/subscription?remove_failed=1",
            status_code=status.HTTP_303_SEE_OTHER,
        )
    audit.record(session, viewer.id, "remove_from_plex", "app_user", user_id)
    return _redirect(user_id)


@router.post("/users/remove-from-server")
def remove_from_server(
    ids: list[int] = Form(default=[]),
    viewer: AppUser = Depends(require_role(Role.superadmin, Role.admin)),
    session: Session = Depends(get_session),
):
    """The ticked people of the home list. Only who is still due: somebody may
    have paid since the page was opened."""
    wanted = set(ids)
    targets = [
        r["user"] for r in removals.due(session, users_svc.list_users_for(session, viewer))
        if r["user"].id in wanted and users_svc.can_manage_user(viewer, r["user"])
    ]
    removed = failed = 0
    for u in targets:
        if access_service.remove_from_plex(session, u):
            removed += 1
            audit.record(session, viewer.id, "remove_from_plex", "app_user", u.id)
        else:
            failed += 1
            if failed == 2:
                break  # Plex is down: don't hold the page a timeout per person
    return RedirectResponse(
        f"/?removed={removed}&left={len(targets) - removed}",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.post("/users/{user_id}/libraries")
def set_libraries(
    user_id: int,
    libraries: list[str] = Form(default=[]),
    viewer: AppUser = Depends(require_role(Role.superadmin, Role.admin)),
    session: Session = Depends(get_session),
):
    target = _managed_target(session, viewer, user_id)
    if not libraries:
        # An empty list means "all of them" everywhere else (Plex included):
        # saving it would widen the access instead of taking it away.
        return RedirectResponse(
            f"/users/{target.id}/subscription?no_library=1#accesso",
            status_code=status.HTTP_303_SEE_OTHER,
        )
    before = set(access_service.own_libraries(session, target))
    access_service.apply_libraries(session, target, libraries)
    audit.record(session, viewer.id, "set_libraries", "app_user", user_id,
                 {"given": sorted(set(libraries) - before),
                  "taken": sorted(before - set(libraries))})
    return _redirect(user_id)


@router.post("/users/{user_id}/temp-libraries")
def give_temp_libraries(
    user_id: int,
    background: BackgroundTasks,
    libraries: list[str] = Form(default=[]),
    until: str = Form(""),
    notify: bool = Form(False),
    viewer: AppUser = Depends(require_role(Role.superadmin, Role.admin)),
    session: Session = Depends(get_session),
):
    target = _managed_target(session, viewer, user_id)
    try:
        last_day = date.fromisoformat(until)
    except ValueError:
        last_day = date.min
    live = {s["title"] for s in plex_service.list_sections_safe()}
    titles = [t for t in dict.fromkeys(libraries) if t in live]
    given = temp_access.give(
        session, target, titles, last_day, viewer.id
    ) if last_day >= local_date(utcnow()) else []
    if given and notify and target.is_active and not target.access_suspended:
        background.add_task(notifications.send_library_given, target.id, given, last_day)
    return RedirectResponse(
        f"/users/{user_id}/subscription{'' if given else '?temp_refused=1'}#accesso",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.post("/users/{user_id}/temp-libraries/{row_id}/end")
def end_temp_library(
    user_id: int,
    row_id: int,
    viewer: AppUser = Depends(require_role(Role.superadmin, Role.admin)),
    session: Session = Depends(get_session),
):
    target = _managed_target(session, viewer, user_id)
    temp_access.end_now(session, target, row_id, viewer.id)
    return RedirectResponse(f"/users/{user_id}/subscription#accesso",
                            status_code=status.HTTP_303_SEE_OTHER)

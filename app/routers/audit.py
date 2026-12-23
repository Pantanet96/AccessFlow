"""Audit trail + sent-notifications history.

Audit tab: SuperAdmin/Admin only. Notifications tab: also moderators, scoped to
their own users.
"""
from datetime import date, datetime, time, timedelta
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse
from sqlmodel import Session

from app.auth.deps import require_role
from app.db import get_session
from app.models import AppUser, NotificationType, Role
from app.models.tables import from_local
from app.services import audit
from app.services import notification_preview as notification_preview_service
from app.templating import templates

router = APIRouter()

PAGE_SIZE = 100


def _day_start(value: str | None, plus_days: int = 0) -> datetime | None:
    """Start of a YYYY-MM-DD day in the app's timezone, as naive UTC. Anything
    that isn't a usable date -> None (the filter is ignored)."""
    try:
        day = date.fromisoformat(value or "") + timedelta(days=plus_days)
        return from_local(datetime.combine(day, time.min))
    except (ValueError, OverflowError):
        return None


def _activity(session: Session, person: str, action: str,
              date_from: str, date_to: str, before: str) -> dict:
    person_id = int(person) if person.isdecimal() and len(person) < 19 else None
    before_id = int(before) if before.isdecimal() and len(before) < 19 else None
    since, until = _day_start(date_from), _day_start(date_to, plus_days=1)
    filters = {
        "person": person if person_id is not None or person == "system" else "",
        "action": action,
        "date_from": date_from if since else "",
        "date_to": date_to if until else "",
    }
    # One more than a page, to know whether there is an older one.
    entries = audit.list_recent(
        session, limit=PAGE_SIZE + 1, person_id=person_id, system=person == "system",
        action=action or None, since=since, until=until, before_id=before_id,
    )
    has_older = len(entries) > PAGE_SIZE
    entries = entries[:PAGE_SIZE]
    active = {k: v for k, v in filters.items() if v}
    base = "/audit?" + urlencode({"tab": "activity", **active})
    return {
        "days": audit.by_day(audit.merge_repeats(entries)),
        "people": audit.people_options(session),
        "actions": audit.action_options(session),
        "f": filters,
        "filtered": bool(active),
        "newest_url": base if before_id is not None else None,
        "older_url": f"{base}&before={entries[-1]['id']}" if has_older else None,
    }


@router.get("/audit", response_class=HTMLResponse)
def audit_page(
    request: Request,
    tab: str = "activity",
    user: str | None = None,
    type: str | None = None,
    status: str | None = None,
    person: str = "",
    action: str = "",
    date_from: str = "",
    date_to: str = "",
    before: str = "",
    viewer: AppUser = Depends(
        require_role(Role.superadmin, Role.admin, Role.moderator)
    ),
    session: Session = Depends(get_session),
):
    is_moderator = viewer.role == Role.moderator
    # Moderators only ever see notifications (the audit tab is admin-only), and only
    # for their own users.
    if is_moderator:
        tab = "notifications"
    for_manager_id = viewer.id if is_moderator else None

    ctx = {"current_user": viewer, "tab": tab, "is_moderator": is_moderator}

    if tab == "notifications":
        ntype = None
        if type:
            try:
                ntype = NotificationType(type)
            except ValueError:
                ntype = None  # unknown value -> ignore the type filter
        user_id = None
        if user:
            try:
                user_id = int(user)
            except ValueError:
                user_id = None  # unknown value -> ignore the recipient filter
        ctx.update({
            "days": audit.by_day(audit.list_notifications(
                session, for_manager_id=for_manager_id,
                user_id=user_id, ntype=ntype, status=status,
            )),
            "recipients": audit.notification_recipients(session, for_manager_id),
            "ntypes": audit.notification_type_options(),
            "f_user": user_id,
            "f_type": type or "",
            "f_status": status or "",
        })
    else:
        ctx.update(_activity(session, person, action, date_from, date_to, before))

    return templates.TemplateResponse(request, "audit.html", ctx)


@router.get("/audit/notifications/{log_id}/preview", response_class=HTMLResponse)
def notification_preview(
    request: Request,
    log_id: int,
    viewer: AppUser = Depends(
        require_role(Role.superadmin, Role.admin, Role.moderator)
    ),
    session: Session = Depends(get_session),
):
    """Popup fragment: the message regenerated now (never stored)."""
    for_manager_id = viewer.id if viewer.role == Role.moderator else None
    row = audit.get_notification(session, log_id, for_manager_id)
    if row is None:
        raise HTTPException(status_code=404)
    return templates.TemplateResponse(request, "audit_preview.html", {
        "n": audit.describe_notification(session, row),
        "p": notification_preview_service.build_preview(session, row),
    })

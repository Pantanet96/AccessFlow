"""How much the contents are appreciated and who stopped watching (Admin + SuperAdmin)."""
from fastapi import APIRouter, BackgroundTasks, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlmodel import Session

from app import scheduler
from app.auth.deps import require_capability, require_role
from app.db import get_session
from app.models import AppUser, Role
from app.permissions import Capability
from app.services import appreciation, audit, job_runs, viewings
from app.templating import templates

router = APIRouter()
JOB = "viewings"


@router.get("/appreciation", response_class=HTMLResponse)
def appreciation_page(
    request: Request,
    days: str = "",
    started: str = "",
    viewer: AppUser = Depends(require_capability(Capability.view_reports)),
    session: Session = Depends(get_session),
):
    picked = int(days) if days in {str(d) for d in appreciation.IDLE_CHOICES} else appreciation.IDLE_DAYS
    source = viewings.name()
    return templates.TemplateResponse(request, "appreciation.html", {
        "current_user": viewer,
        "source": source,
        "can_read_now": viewer.role == Role.superadmin,
        # `started`: the background task may not have begun yet.
        "reading": bool(source) and (scheduler.is_running(JOB) or bool(started)),
        "last_run": job_runs.last_run(session, JOB) if source else None,
        "result": appreciation.latest(session) if source else None,
        "weights": appreciation.WEIGHTS,
        "min_people": appreciation.MIN_PEOPLE,
        "min_titles": appreciation.MIN_TITLES,
        "big_change": appreciation.CHANGE,
        "days": picked,
        "day_choices": appreciation.IDLE_CHOICES,
        "idle": appreciation.idle(session, viewer, picked) if source else [],
        "automatic": appreciation.automatic(session, viewer) if source else [],
        "unknown": appreciation.unknown(session, viewer) if source else [],
    })


@router.post("/appreciation/refresh")
def refresh_now(
    background: BackgroundTasks,
    viewer: AppUser = Depends(require_role(Role.superadmin)),
    session: Session = Depends(get_session),
):
    if not viewings.enabled():
        return RedirectResponse("/settings?group=visioni", status_code=303)
    audit.record(session, viewer.id, "run_job_now", detail={"job": JOB})
    background.add_task(scheduler.run_job_now, JOB)  # minutes, with a long history
    return RedirectResponse("/appreciation?started=1", status_code=303)

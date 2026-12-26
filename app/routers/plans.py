"""SuperAdmin plan management routes."""
from fastapi import APIRouter, Depends, Form, HTTPException, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlmodel import Session

from app.auth.deps import require_role
from app.db import get_session
from app.i18n import gettext as _
from app.models import AppUser, Plan, Role
from app.services import audit, plex_service
from app.services import plans as plans_svc
from app.templating import templates

router = APIRouter()


def _euros_to_cents(value: str) -> int:
    try:
        return int(round(float(value.replace(",", ".")) * 100))
    except (ValueError, AttributeError, OverflowError):
        return 0


def _rules(hours: str, rate: str, at_end: str, let_finish: bool, max_streams: str) -> dict:
    """The fields of hours and credit plans, and the streams at the same time."""
    return {
        "hours": _int_or_none(hours), "rate_cents": _euros_to_cents(rate),
        "cut_sharing": at_end == "cut", "let_finish": let_finish,
        "max_streams": _int_or_none(max_streams),
    }


def _int_or_none(value: str) -> int | None:
    return int(value) if value and value.isdecimal() and int(value) > 0 else None


def _render(request, viewer, session, error=None):
    rows = plans_svc.list_all(session)
    in_use = {p.id: plans_svc.is_in_use(session, p.id) for p in rows}
    import json as _json

    plan_libs = {
        p.id: (_json.loads(p.libraries) if p.libraries else []) for p in rows
    }
    return templates.TemplateResponse(
        request,
        "plans.html",
        {
            "current_user": viewer,
            "plans": rows,
            "in_use": in_use,
            "plan_libs": plan_libs,
            "plan_types": {p.id: plans_svc.type_of(p) for p in rows},
            "sections": plex_service.list_sections_safe(),
            "error": error,
        },
    )


def _refused(request, viewer, session, exc: ValueError):
    resp = _render(request, viewer, session, error=(
        _("An hours plan needs the hours; a credit plan needs the credit and the price per hour.")
        if isinstance(exc, plans_svc.PlanNoHours)
        else _("A paid plan needs a duration in months or days.")))
    resp.status_code = status.HTTP_400_BAD_REQUEST
    return resp


@router.get("/plans", response_class=HTMLResponse)
def plans_page(
    request: Request,
    viewer: AppUser = Depends(require_role(Role.superadmin)),
    session: Session = Depends(get_session),
):
    return _render(request, viewer, session)


@router.post("/plans")
def create_plan(
    request: Request,
    name: str = Form(...),
    plan_type: str = Form("paid"),
    price: str = Form("0"),
    duration_months: str = Form(""),
    duration_days: str = Form(""),
    libraries: list[str] = Form(default=[]),
    offer_after_trial: bool = Form(False),
    hours: str = Form(""),
    rate: str = Form("0"),
    at_end: str = Form("stop"),
    let_finish: bool = Form(False),
    max_streams: str = Form(""),
    viewer: AppUser = Depends(require_role(Role.superadmin)),
    session: Session = Depends(get_session),
):
    try:
        plans_svc.create_plan(
            session,
            name=name,
            plan_type=plan_type,
            price_cents=_euros_to_cents(price),
            duration_months=_int_or_none(duration_months),
            duration_days=_int_or_none(duration_days),
            libraries=libraries or None,
            offer_after_trial=offer_after_trial,
            **_rules(hours, rate, at_end, let_finish, max_streams),
        )
    except (plans_svc.PlanNoDuration, plans_svc.PlanNoHours) as exc:
        return _refused(request, viewer, session, exc)
    audit.record(session, viewer.id, "create_plan", detail={"name": name, "type": plan_type})
    return RedirectResponse("/plans", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/plans/{plan_id}/edit")
def edit_plan(
    request: Request,
    plan_id: int,
    name: str = Form(...),
    price: str = Form("0"),
    duration_months: str = Form(""),
    duration_days: str = Form(""),
    active: str = Form("false"),
    libraries: list[str] = Form(default=[]),
    offer_after_trial: bool = Form(False),
    hours: str = Form(""),
    rate: str = Form("0"),
    at_end: str = Form("stop"),
    let_finish: bool = Form(False),
    max_streams: str = Form(""),
    viewer: AppUser = Depends(require_role(Role.superadmin)),
    session: Session = Depends(get_session),
):
    plan = session.get(Plan, plan_id)
    if plan is None:
        raise HTTPException(status_code=404)
    try:
        plans_svc.update_plan(
            session,
            plan,
            name=name,
            price_cents=_euros_to_cents(price),
            duration_months=_int_or_none(duration_months),
            duration_days=_int_or_none(duration_days),
            active=(active == "on"),
            libraries=libraries or None,
            offer_after_trial=offer_after_trial,
            **_rules(hours, rate, at_end, let_finish, max_streams),
        )
    except (plans_svc.PlanNoDuration, plans_svc.PlanNoHours) as exc:
        return _refused(request, viewer, session, exc)
    audit.record(session, viewer.id, "edit_plan", "plan", plan_id)
    return RedirectResponse("/plans", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/plans/{plan_id}/delete")
def delete_plan(
    request: Request,
    plan_id: int,
    viewer: AppUser = Depends(require_role(Role.superadmin)),
    session: Session = Depends(get_session),
):
    plan = session.get(Plan, plan_id)
    if plan is None:
        raise HTTPException(status_code=404)
    try:
        plans_svc.delete_plan(session, plan)
    except plans_svc.PlanInUse:
        return _render(
            request,
            viewer,
            session,
            error=_("Cannot delete a plan in use. Deactivate it instead."),
        )
    audit.record(session, viewer.id, "delete_plan", "plan", plan_id)
    return RedirectResponse("/plans", status_code=status.HTTP_303_SEE_OTHER)

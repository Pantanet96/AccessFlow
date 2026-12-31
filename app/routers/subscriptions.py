"""Subscription detail + plan change + two-step renewal routes."""
from datetime import date, datetime

from fastapi import APIRouter, BackgroundTasks, Depends, Form, HTTPException, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlmodel import Session, select

from app import runtime_config
from app.auth.deps import require_capability, require_user
from app.db import get_session
from app.models import (
    AppUser, Plan, Renewal, RenewalStatus, Role, Subscription, SubscriptionStatus, UserNote,
    local_date, local_noon, utcnow,
)
from app.permissions import Capability, has_capability
from app.services import actions, audit, history, labels, notifications, push, viewings
from app.i18n import get_current_locale
from app.services import meter
from app.services.user_status import expiry_meta, user_state
from app.services import subscriptions as sub_svc
from app.services import users as users_svc
from app.templating import templates

router = APIRouter()


def _typed_day(text: str) -> datetime:
    """A date field. ValueError if it isn't one, or if it is a slip of the
    keyboard (year 0002 or 20026): adding months to those overflows."""
    day = date.fromisoformat(text)
    if not 2000 <= day.year <= 2100:
        raise ValueError(text)
    return local_noon(day)


def _load_target(session: Session, viewer: AppUser, user_id: int) -> AppUser:
    target = session.get(AppUser, user_id)
    if target is None:
        raise HTTPException(status_code=404)
    # Anyone may VIEW their own subscription page (managing it is a separate
    # check — can_manage_user — enforced by the mutating routes below).
    if viewer.id == target.id:
        return target
    if viewer.role == Role.user:
        raise HTTPException(status_code=403)
    if not users_svc.can_manage_user(viewer, target):
        raise HTTPException(status_code=403)
    return target


@router.get("/users/{user_id}/subscription", response_class=HTMLResponse)
def subscription_detail(
    request: Request,
    user_id: int,
    viewer: AppUser = Depends(require_user),
    session: Session = Depends(get_session),
):
    target = _load_target(session, viewer, user_id)
    # Current, not active: an overdue (`expired`) sub must stay visible and
    # renewable here, or "Collect" only offers "Assign plan" -> a second sub.
    sub = sub_svc.get_current_subscription(session, target.id)
    plan = session.get(Plan, sub.plan_id) if sub else None
    renewals = sub_svc.list_renewals(session, sub.id) if sub else []
    # Acting on the sub (plan/renew/remind/access) requires hierarchy rights;
    # nobody manages their own plan (except the superadmin owner).
    can_manage = (
        viewer.role != Role.user and users_svc.can_manage_user(viewer, target)
    )
    can_renew = (
        can_manage
        and has_capability(viewer, Capability.renew_subscription)
        and sub is not None
        and plan is not None
        and plan.is_paid
        and not plan.is_trial
        and not plan.is_unlimited
    )
    # Reminder is meaningful for any sub with an expiry the viewer can act on
    # (broader than can_renew, which excludes trial/unlimited).
    can_remind = (
        can_manage
        and has_capability(viewer, Capability.renew_subscription)
        and sub is not None
        and (sub.expiry_at is not None or meter.counted(plan, sub))
    )
    # Trial renewal: converting to a paid plan is a paid-plan change + a renewal
    # (moderator OK); extending hands out free days, so it needs change_plan_any.
    is_trial_sub = (
        can_manage and sub is not None and plan is not None and plan.is_trial
        and has_capability(viewer, Capability.renew_subscription)
    )
    can_convert_trial = is_trial_sub and has_capability(viewer, Capability.change_plan_paid)
    can_extend_trial = is_trial_sub and has_capability(viewer, Capability.change_plan_any)
    reminder_sent = request.query_params.get("sent")
    suspend_failed = bool(request.query_params.get("suspend_failed"))
    remove_failed = bool(request.query_params.get("remove_failed"))
    reactivate_failed = (
        bool(request.query_params.get("reactivate_failed")) and target.access_suspended)
    can_change_paid = can_manage and has_capability(viewer, Capability.change_plan_paid)
    can_change_any = can_manage and has_capability(viewer, Capability.change_plan_any)
    plans = sub_svc.list_plans(session) if (can_change_paid or can_change_any) else []
    is_admin = viewer.role in (Role.superadmin, Role.admin)
    can_rename = viewer.role != Role.user and can_manage
    can_manage_roles = viewer.role == Role.superadmin and target.role != Role.superadmin
    can_assign_manager = is_admin and target.role == Role.user
    can_delete = (
        is_admin and target.id != viewer.id
        and target.role != Role.superadmin and target.is_active
        and users_svc.can_manage_user(viewer, target)
    )
    manager_candidates = (
        users_svc.manager_candidates(session) if can_assign_manager else []
    )
    roles = [r for r in Role if r != Role.superadmin]
    sections = []
    user_libraries, temp_libraries = [], []
    if is_admin:
        from app.services import access_service, plex_service

        sections = plex_service.list_sections_safe()
        # An empty list means all of them: show it as it is on Plex.
        user_libraries = (access_service.own_libraries(session, target)
                          or [s["title"] for s in sections])
        temp_libraries = access_service.temporary(session, target.id)
    meta = meter.add_to(
        expiry_meta(sub.start_at, sub.expiry_at, local_date(utcnow())), plan, sub,
        get_current_locale()) if sub else None
    info = (
        {**meta, "plan": plan.name if plan else "—", "expiry": sub.expiry_at,
         "wont_renew": sub.wont_renew, "_active": sub.status == SubscriptionStatus.active}
        if sub else None
    )
    manager = session.get(AppUser, target.manager_id) if target.manager_id else None
    entries, summary = history.build(session, target) if can_manage else ([], None)
    notes = []
    if can_manage:
        notes = [
            {"id": n.id, "text": n.text, "when": n.created_at, "author": name,
             "can_delete": is_admin or n.author_id == viewer.id}
            for n, name in session.exec(
                select(UserNote, AppUser.real_name)
                .join(AppUser, AppUser.id == UserNote.author_id, isouter=True)
                .where(UserNote.user_id == target.id)
                .order_by(UserNote.id.desc())
            ).all()
        ]
    return templates.TemplateResponse(
        request,
        "subscriptions/detail.html",
        {
            "current_user": viewer,
            "target": target,
            "state": user_state(target, info),
            "info": info,
            "manager_name": manager.real_name if manager else None,
            # For whoever manages the user, never for the user themself.
            "history": entries,
            "summary": summary,
            "notes": notes,
            "labels": labels.by_user(session, [target.id]).get(target.id, []) if can_manage else [],
            "known_labels": labels.available(session, viewer) if can_manage else [],
            "can_add_friends": (
                can_change_any and sub is None and target.is_active
                and target.role == Role.user and sub_svc.friends_plan(session) is not None
            ),
            "lib_count": (
                sum(s["title"] in {*user_libraries, *(t.title for t in temp_libraries)}
                    for s in sections), len(sections)) if sections else None,
            "sub": sub,
            "plan": plan,
            "used_up": meter.used_up(plan, sub),
            "ended_for_good": bool(plan and plan.metering) and meter.over(plan, sub, utcnow()),
            "renewals": renewals,
            "plans": plans,
            "can_renew": can_renew,
            "can_convert_trial": can_convert_trial,
            "can_extend_trial": can_extend_trial,
            "trial_max_days": sub_svc.TRIAL_MAX_DAYS,
            "trial_default_days": sub_svc.TRIAL_DEFAULT_DAYS,
            "paid_plans": [
                p for p in plans if p.is_paid and not p.is_trial and not p.is_unlimited
            ],
            "can_remind": can_remind,
            "reminder_sent": reminder_sent,
            "suspend_failed": suspend_failed,
            "remove_failed": remove_failed,
            "reactivate_failed": reactivate_failed,
            "temp_refused": bool(request.query_params.get("temp_refused")),
            "today": local_date(utcnow()).isoformat(),
            "no_library": bool(request.query_params.get("no_library")),
            "can_change_paid": can_change_paid,
            "can_change_any": can_change_any,
            "can_manage": can_manage,
            "viewings_source": viewings.name() if can_manage else "",
            "push_on": can_manage and target.id in push.reachable(session),
            "is_admin": is_admin,
            "can_rename": can_rename,
            "can_manage_roles": can_manage_roles,
            "can_assign_manager": can_assign_manager,
            "can_delete": can_delete,
            "manager_candidates": manager_candidates,
            "roles": roles,
            "sections": sections,
            "user_libraries": user_libraries,
            "temp_libraries": temp_libraries,
            "plan_by_id": {p.id: p for p in sub_svc.list_plans(session, only_active=False)},
        },
    )


@router.post("/users/{user_id}/subscription/plan")
def change_or_create_plan(
    user_id: int,
    plan_slug: str = Form(...),
    trial_days: str = Form(""),
    start_date: str = Form(""),
    periods: int = Form(1),
    viewer: AppUser = Depends(require_user),
    session: Session = Depends(get_session),
):
    target = _load_target(session, viewer, user_id)
    # Hierarchy + self rule: you may set a plan only for someone strictly below
    # you (managers only for their own users); nobody sets their own plan.
    if not users_svc.can_manage_user(viewer, target):
        raise HTTPException(status_code=403)

    plan = sub_svc.get_plan_by_slug(session, plan_slug)
    if plan is None:
        raise HTTPException(status_code=404)

    # Paid plan -> change_plan_paid (moderator OK); free/trial/F&F -> change_plan_any.
    needed = Capability.change_plan_paid if plan.is_paid else Capability.change_plan_any
    if not has_capability(viewer, needed):
        raise HTTPException(status_code=403)

    days = int(trial_days) if (plan.is_trial and trial_days.isdigit()) else None
    periods = max(1, periods)  # paid first-setup: pay N periods up-front in one go
    # Manual start: first assignment, or moving Trial/F&F -> paid, or fixing a
    # wrong start (e.g. users already on the server at first setup).
    start = None
    if start_date:
        try:
            start = _typed_day(start_date)
        except ValueError:
            start = None
    actions.set_plan(session, viewer, target, plan, trial_days=days, start=start, periods=periods)
    return RedirectResponse(
        f"/users/{user_id}/subscription", status_code=status.HTTP_303_SEE_OTHER
    )


@router.post("/users/{user_id}/subscription/expiry")
def set_expiry(
    user_id: int,
    expiry_date: str = Form(...),
    viewer: AppUser = Depends(require_user),
    session: Session = Depends(get_session),
):
    """Admin/superadmin manual expiry override (corrections / exceptions).
    Sets the date only; access is enforced by the daily job and the
    suspend/reactivate buttons."""
    if viewer.role not in (Role.superadmin, Role.admin):
        raise HTTPException(status_code=403)
    target = _load_target(session, viewer, user_id)
    if not users_svc.can_manage_user(viewer, target):
        raise HTTPException(status_code=403)
    sub = sub_svc.get_current_subscription(session, target.id)
    if sub is None:
        raise HTTPException(status_code=404)
    try:
        day = local_date(_typed_day(expiry_date))
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid date")
    actions.set_expiry(session, viewer, sub, day)
    return RedirectResponse(
        f"/users/{user_id}/subscription", status_code=status.HTTP_303_SEE_OTHER
    )


def _admin_of(session: Session, viewer: AppUser, sub_id: int) -> tuple[Subscription, AppUser]:
    """Corrections, like the expiry date: admins only, never on themselves."""
    if viewer.role not in (Role.superadmin, Role.admin):
        raise HTTPException(status_code=403)
    sub = session.get(Subscription, sub_id)
    return sub, _load_sub_for_renew(session, viewer, sub)


def _typed_cents(text: str) -> int:
    value = float(text.replace(",", "."))
    if not 0 <= value <= 1_000_000:  # also refuses nan
        raise ValueError(text)
    return round(value * 100)


@router.post("/subscriptions/{sub_id}/balance")
def set_balance(
    sub_id: int,
    hours: str = Form("0"),
    minutes: str = Form("0"),
    credit: str = Form("0"),
    viewer: AppUser = Depends(require_user),
    session: Session = Depends(get_session),
):
    """Correct the hours or credit left."""
    sub, target = _admin_of(session, viewer, sub_id)
    plan = session.get(Plan, sub.plan_id)
    try:
        if plan.metering == "hours":
            h, m = int(hours or 0), int(minutes or 0)
            if not (0 <= h <= 100_000 and 0 <= m < 60):
                raise ValueError(hours)
            value = h * 3600 + m * 60
        else:
            value = _typed_cents(credit)
        ok = actions.set_balance(session, viewer, target, sub, value)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid amount")
    query = "" if ok else "?reactivate_failed=1"
    return RedirectResponse(f"/users/{sub.user_id}/subscription{query}", status_code=303)


@router.post("/subscriptions/{sub_id}/rate")
def set_rate(
    sub_id: int,
    rate: str = Form(""),
    viewer: AppUser = Depends(require_user),
    session: Session = Depends(get_session),
):
    """Their own price per hour, on a credit plan; empty = the plan's."""
    sub, _target = _admin_of(session, viewer, sub_id)
    try:
        actions.set_rate(session, viewer, sub, _typed_cents(rate) if rate.strip() else None)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid price")
    return RedirectResponse(f"/users/{sub.user_id}/subscription", status_code=303)


@router.get("/requests", response_class=HTMLResponse)
def renewal_requests(
    request: Request,
    viewer: AppUser = Depends(require_capability(Capability.renew_subscription)),
    session: Session = Depends(get_session),
):
    pendings = session.exec(
        select(Renewal)
        .where(Renewal.status == "pending")
        .order_by(Renewal.created_at)
    ).all()
    rows = []
    for r in pendings:
        sub = session.get(Subscription, r.subscription_id)
        if sub is None:
            continue
        user = session.get(AppUser, sub.user_id)
        if user is None:
            continue
        if viewer.role == Role.moderator and user.manager_id != viewer.id:
            continue
        plan = session.get(Plan, r.plan_id)
        rows.append({"renewal": r, "user": user, "plan": plan})
    # "To collect" side: paid subs expiring within the digest window that don't yet
    # have a pending renewal (mutually exclusive with the pending rows above).
    lookahead = runtime_config.digest_lookahead()
    manager_id = None if viewer.role in (Role.superadmin, Role.admin) else viewer.id
    collectables = notifications.collectables(
        session, manager_id=manager_id, lookahead=lookahead
    )
    total_cents = sum(c["amount_cents"] for c in collectables)
    return templates.TemplateResponse(
        request, "requests.html", {
            "current_user": viewer,
            "rows": rows,
            "collectables": collectables,
            "collectables_total": f"{total_cents / 100:.2f}",
            "lookahead": lookahead,
        }
    )


@router.post("/subscriptions/{sub_id}/request-renewal")
def request_renewal(
    sub_id: int,
    background: BackgroundTasks,
    causale: str = Form(""),
    periods: int = Form(1),
    viewer: AppUser = Depends(require_user),
    session: Session = Depends(get_session),
):
    sub = session.get(Subscription, sub_id)
    if sub is None or sub.user_id != viewer.id:
        raise HTTPException(status_code=403)
    if sub_svc.has_pending_renewal(session, sub.id):
        return RedirectResponse("/", status_code=303)
    try:
        renewal = sub_svc.create_renewal(
            session, sub, actor_id=viewer.id, collected_by=viewer.manager_id,
            periods=periods,
        )
    except ValueError:
        return RedirectResponse("/", status_code=303)
    if causale.strip():
        renewal.causale = causale.strip()
        session.add(renewal)
        session.commit()
    audit.record(session, viewer.id, "request_renewal", "subscription", sub_id)
    background.add_task(notifications.send_renewal_notice, renewal.id, paid=False)
    return RedirectResponse("/", status_code=303)


@router.post("/renewals/{renewal_id}/delete")
def delete_renewal(
    renewal_id: int,
    viewer: AppUser = Depends(require_user),
    session: Session = Depends(get_session),
):
    renewal = session.get(Renewal, renewal_id)
    if renewal is None:
        raise HTTPException(status_code=404)
    if renewal.status != RenewalStatus.pending:
        raise HTTPException(status_code=400)  # only pending requests are deletable
    sub = session.get(Subscription, renewal.subscription_id)
    if sub is None:
        raise HTTPException(status_code=404)
    target = session.get(AppUser, sub.user_id)
    is_owner = viewer.id == sub.user_id
    is_manager = (
        has_capability(viewer, Capability.renew_subscription)
        and target is not None
        and users_svc.can_manage_user(viewer, target)
    )
    if not (is_owner or is_manager):
        raise HTTPException(status_code=403)
    actions.delete_renewal(session, viewer, renewal)
    dest = "/" if viewer.role == Role.user else "/requests"
    return RedirectResponse(dest, status_code=status.HTTP_303_SEE_OTHER)


def _load_sub_for_renew(
    session: Session, viewer: AppUser, sub: Subscription | None
) -> AppUser:
    if sub is None:
        raise HTTPException(status_code=404)
    target = session.get(AppUser, sub.user_id)
    if target is None:
        raise HTTPException(status_code=404)
    if not has_capability(viewer, Capability.renew_subscription):
        raise HTTPException(status_code=403)
    if not users_svc.can_manage_user(viewer, target):
        raise HTTPException(status_code=403)
    return target


@router.post("/subscriptions/{sub_id}/renew")
def create_renewal(
    sub_id: int,
    periods: int = Form(1),
    viewer: AppUser = Depends(require_user),
    session: Session = Depends(get_session),
):
    sub = session.get(Subscription, sub_id)
    target = _load_sub_for_renew(session, viewer, sub)
    try:
        actions.create_renewal(session, viewer, target, sub, periods)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return RedirectResponse(
        f"/users/{sub.user_id}/subscription", status_code=status.HTTP_303_SEE_OTHER
    )


@router.post("/subscriptions/{sub_id}/wont-renew")
def wont_renew(
    sub_id: int,
    value: bool = Form(True),
    next: str = Form(""),
    viewer: AppUser = Depends(require_user),
    session: Session = Depends(get_session),
):
    sub = session.get(Subscription, sub_id)
    _load_sub_for_renew(session, viewer, sub)
    if sub.status == SubscriptionStatus.cancelled or sub.expiry_at is None:
        raise HTTPException(status_code=400)
    actions.set_wont_renew(session, viewer, sub, value)
    return RedirectResponse(
        "/requests" if next == "/requests" else f"/users/{sub.user_id}/subscription",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.post("/subscriptions/{sub_id}/trial/convert")
def convert_trial(
    sub_id: int,
    plan_slug: str = Form(...),
    periods: int = Form(1),
    viewer: AppUser = Depends(require_user),
    session: Session = Depends(get_session),
):
    """Trial -> paid plan, then the classic flow: a pending renewal to mark paid
    (paying it re-grants access)."""
    sub = session.get(Subscription, sub_id)
    target = _load_sub_for_renew(session, viewer, sub)
    if not has_capability(viewer, Capability.change_plan_paid):
        raise HTTPException(status_code=403)
    plan = sub_svc.get_plan_by_slug(session, plan_slug)
    if plan is None or not plan.active:
        raise HTTPException(status_code=404)
    try:
        sub_svc.convert_trial(
            session, sub, plan, periods=periods, actor_id=viewer.id,
            collected_by=target.manager_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    audit.record(
        session, viewer.id, "change_plan", "app_user", target.id, {"plan": plan.slug}
    )
    audit.record(
        session, viewer.id, "create_renewal", "subscription", sub_id,
        {"periods": max(1, periods)},
    )
    from app.services import access_service

    access_service.sync_overseerr_permissions(session, target)
    return RedirectResponse(
        f"/users/{sub.user_id}/subscription", status_code=status.HTTP_303_SEE_OTHER
    )


@router.post("/subscriptions/{sub_id}/trial/extend")
def extend_trial(
    sub_id: int,
    days: int = Form(...),
    hours: int = Form(0),
    viewer: AppUser = Depends(require_user),
    session: Session = Depends(get_session),
):
    """Give a trial more days (max TRIAL_MAX_DAYS) and re-grant access."""
    sub = session.get(Subscription, sub_id)
    target = _load_sub_for_renew(session, viewer, sub)
    if not has_capability(viewer, Capability.change_plan_any):
        raise HTTPException(status_code=403)
    try:
        ok = actions.extend_trial(session, viewer, target, sub, days, hours)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    query = "" if ok else "?reactivate_failed=1"
    return RedirectResponse(
        f"/users/{sub.user_id}/subscription{query}", status_code=status.HTTP_303_SEE_OTHER
    )


@router.post("/subscriptions/{sub_id}/remind")
def send_reminder_now(
    sub_id: int,
    viewer: AppUser = Depends(require_user),
    session: Session = Depends(get_session),
):
    sub = session.get(Subscription, sub_id)
    _load_sub_for_renew(session, viewer, sub)  # reuse renew/collect 404/403 perms
    sent = actions.remind(session, viewer, sub)
    return RedirectResponse(
        f"/users/{sub.user_id}/subscription?sent={sent}",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.post("/renewals/{renewal_id}/pay")
def pay_renewal(
    renewal_id: int,
    background: BackgroundTasks,
    causale: str = Form(...),
    viewer: AppUser = Depends(require_user),
    session: Session = Depends(get_session),
):
    renewal = session.get(Renewal, renewal_id)
    if renewal is None:
        raise HTTPException(status_code=404)
    sub = session.get(Subscription, renewal.subscription_id)
    _load_sub_for_renew(session, viewer, sub)
    try:
        ok = actions.pay_renewal(session, viewer, renewal, causale)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    query = "" if ok else "?reactivate_failed=1"
    background.add_task(notifications.send_renewal_notice, renewal_id, paid=True)
    return RedirectResponse(
        f"/users/{sub.user_id}/subscription{query}", status_code=status.HTTP_303_SEE_OTHER
    )

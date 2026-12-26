"""Time for free, to one person or many (admin + superadmin)."""
import hashlib
import secrets
import threading

from fastapi import APIRouter, BackgroundTasks, Depends, Form, Query, Request
from fastapi.responses import HTMLResponse
from sqlmodel import Session

from app.auth.deps import require_role
from app.db import get_session
from app.i18n import get_current_locale
from app.i18n import gettext as _
from app.models import AppUser, Plan, Role
from app.services import actions, broadcast, gifts, meter, notifications, push
from app.services import subscriptions as sub_svc
from app.services import users as users_svc
from app.templating import templates

router = APIRouter()
_admins = require_role(Role.superadmin, Role.admin)

# Confirmation pages already used: a double click must not give twice. After a
# restart the fingerprint still says that something changed.
_used: list[str] = []
_lock = threading.Lock()


def _people(session: Session, viewer: AppUser, ids: list[int]) -> list[AppUser]:
    wanted = set(ids)
    return [u for u in users_svc.list_users_for(session, viewer)
            if u.id in wanted and u.is_active and users_svc.can_manage_user(viewer, u)]


def _kinds(session: Session, people: list[AppUser]) -> set[str]:
    """Which fields the page needs: "hours", "credit"."""
    found = set()
    for u in people:
        sub = sub_svc.get_current_subscription(session, u.id)
        plan = session.get(Plan, sub.plan_id) if sub else None
        if meter.counted(plan, sub):
            found.add(plan.metering)
    return found


def _page(request, viewer, session, people, *, form=None, **extra):
    return templates.TemplateResponse(request, "gift.html", {
        "current_user": viewer,
        "people": people,
        "kinds": _kinds(session, people),
        "form": {"days": "", "hours": "", "credit": "", "reason": "",
                 "also_ended": len(people) == 1, "tell": True, **(form or {})},
        "limits": gifts,
        **extra,
    }, status_code=400 if extra.get("error") else 200)


def _fingerprint(rows: list[gifts.Row]) -> str:
    """What the confirmation page showed. What is left goes down by itself every
    minute: the last top-up says as well whether something was added."""
    seen = [(r.user.id, r.why_not, r.sub and (r.sub.plan_id, r.sub.expiry_at, r.sub.balance_full))
            for r in rows]
    return hashlib.sha256(repr(seen).encode()).hexdigest()[:16]


def _confirm(request, viewer, session, people, form, gift, rows, **extra):
    locale = get_current_locale()

    def left(plan, sub):
        return meter.left_text(plan, sub, locale) if meter.counted(plan, sub) else ""

    given = [r for r in rows if r.after]
    push_ids = push.reachable(session)
    return _page(request, viewer, session, people, form=form, confirm={
        "gift": gifts.text(gift, locale),
        "rows": [{"user": r.user, "plan": r.plan.name, "gift": gifts.text(r.gift, locale),
                  "from": r.sub.expiry_at, "to": r.after.expiry_at,
                  "left_from": left(r.plan, r.sub), "left_to": left(r.plan, r.after),
                  "back": r.user.access_suspended and gifts.ended(r.plan, r.sub)}
                 for r in given],
        "skipped": [r for r in rows if not r.after],
        "reached": sum(bool(broadcast.channels(r.user, push_ids)) for r in given),
        "token": secrets.token_urlsafe(16),
        "seen": _fingerprint(rows),
    }, **extra)


@router.get("/gift", response_class=HTMLResponse)
def gift_form(
    request: Request,
    ids: list[int] = Query([]),
    viewer: AppUser = Depends(_admins),
    session: Session = Depends(get_session),
):
    return _page(request, viewer, session, _people(session, viewer, ids))


def _whole(text: str, most: int) -> int:
    value = int(text.strip() or 0)
    if not 0 <= value <= most:
        raise ValueError(text)
    return value


def _money(text: str) -> int:
    value = float(text.strip().replace(",", ".") or 0)
    if not 0 <= value <= gifts.MAX_CREDIT_CENTS / 100:  # also refuses nan
        raise ValueError(text)
    return round(value * 100)


@router.post("/gift", response_class=HTMLResponse)
def gift_send(
    request: Request,
    background: BackgroundTasks,
    ids: list[int] = Form([]),
    days: str = Form(""),
    hours: str = Form(""),
    credit: str = Form(""),
    reason: str = Form(""),
    also_ended: bool = Form(False),
    tell: bool = Form(False),
    step: str = Form("form"),
    token: str = Form(""),
    seen: str = Form(""),
    viewer: AppUser = Depends(_admins),
    session: Session = Depends(get_session),
):
    """The people ticked in the list -> form -> preview -> give."""
    people = _people(session, viewer, ids)
    if step == "form" or not people:
        return _page(request, viewer, session, people)
    form = {"days": days, "hours": hours, "credit": credit,
            "reason": " ".join(reason.split())[:gifts.MAX_REASON],
            "also_ended": also_ended, "tell": tell}
    if step == "edit":
        return _page(request, viewer, session, people, form=form)
    try:
        gift = gifts.Gift(_whole(days, gifts.MAX_DAYS), _whole(hours, gifts.MAX_HOURS), _money(credit))
    except ValueError:
        return _page(request, viewer, session, people, form=form, error=_(
            "Check the amounts: at most %(d)d days, %(h)d hours and %(c)d of credit.") % {
                "d": gifts.MAX_DAYS, "h": gifts.MAX_HOURS, "c": gifts.MAX_CREDIT_CENTS // 100})
    if not gift:
        return _page(request, viewer, session, people, form=form, error=_("Say how much to give."))

    def work_out():
        return [gifts.row(session, u, gift, also_ended=also_ended) for u in people]

    if step != "send" or not token:
        return _confirm(request, viewer, session, people, form, gift, work_out())
    with _lock:
        if token in _used:
            return _page(request, viewer, session, people, already_given=True)
        session.expire_all()  # read before waiting for the lock
        rows = work_out()
        if seen != _fingerprint(rows):
            return _confirm(request, viewer, session, people, form, gift, rows, changed=True)
        _used.append(token)
        del _used[:-200]
        given = [r for r in rows if r.after]
        shut_out = [r.user for r in given
                    if not actions.give(session, viewer, r, form["reason"])]
    if tell:
        background.add_task(notifications.send_gift_notices, [r.sub.id for r in given])
    return _page(request, viewer, session, people, result={
        "gift": gifts.text(gift, get_current_locale()), "n": len(given), "shut_out": shut_out})

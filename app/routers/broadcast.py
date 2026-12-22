"""Manual broadcast, Telegram + email (admin + superadmin)."""
import hashlib
import secrets

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, func, select

from app import runtime_config
from app.auth.deps import require_role, require_user
from app.db import get_session
from app.security import safe_next_url
from app.i18n import get_current_locale
from app.i18n import gettext as _
from app.models import AppUser, Broadcast, NotificationLog, Plan, Role
from app.services import audit, labels, push
from app.services import broadcast as broadcast_svc
from app.services import users as users_svc
from app.services.notification_templates import render_message
from app.templating import templates

router = APIRouter()


# "off" is missing on purpose: only active users get a broadcast.
_STATES = ("active", "soon", "expired", "suspended", "none", "staff")


def _page(request, viewer, session, *, message="", subject="", audience=None, **extra):
    plans = session.exec(select(Plan).order_by(Plan.name)).all()
    return templates.TemplateResponse(request, "broadcast.html", {
        "current_user": viewer,
        "message": message,
        "subject": subject,
        "default_subject": broadcast_svc.subject_for(None, get_current_locale()),
        "max_subject": broadcast_svc.MAX_SUBJECT,
        "audience": audience or broadcast_svc.Audience(),
        "roles": list(Role),
        "states": _STATES,
        "plans": plans,
        "managers": users_svc.manager_candidates(session),
        "labels": labels.available(session, viewer),
        "max_length": broadcast_svc.MAX_LENGTH,
        **extra,
    })


def _fingerprint(users: list[AppUser]) -> str:
    """Who a confirmation page showed, to notice if it changed before sending."""
    return hashlib.sha256(",".join(str(u.id) for u in users).encode()).hexdigest()[:16]


def _confirm(request, viewer, session, message, subject, audience, users, **extra):
    push_ids = push.reachable(session)
    reach = {u.id: [c.value for c in broadcast_svc.channels(u, push_ids)] for u in users}
    # The email as it goes out, in the viewer's language; the way out is per person.
    email_html, _text = render_message(message, get_current_locale(), unsubscribe_url="#")
    return _page(
        request, viewer, session, message=message, subject=subject, audience=audience,
        confirm={
            "email_html": email_html,
            "users": users,
            "reach": reach,
            "email": sum("email" in r for r in reach.values()),
            "telegram": sum("telegram" in r for r in reach.values()),
            "push": sum("push" in r for r in reach.values()),
            "banner_only": sum(not r for r in reach.values()),
            "email_off": not runtime_config.smtp_config()["host"],
            "telegram_off": not runtime_config.telegram_config()["token"],
            "token": secrets.token_urlsafe(16),
            "seen": _fingerprint(users),
        },
        **extra,
    )


@router.get("/broadcast", response_class=HTMLResponse)
def broadcast_form(
    request: Request,
    viewer: AppUser = Depends(require_role(Role.superadmin, Role.admin)),
    session: Session = Depends(get_session),
):
    return _page(request, viewer, session)


@router.post("/broadcast", response_class=HTMLResponse)
def broadcast_send(
    request: Request,
    message: str = Form(""),
    subject: str = Form(""),
    role: list[Role] = Form([]),
    state: list[str] = Form([]),
    plan: list[int] = Form([]),
    manager: list[int] = Form([]),
    label: list[int] = Form([]),
    step: str = Form("preview"),
    token: str = Form(""),
    seen: str = Form(""),
    viewer: AppUser = Depends(require_role(Role.superadmin, Role.admin)),
    session: Session = Depends(get_session),
):
    """Form -> confirmation page (step=preview) -> send (step=send).

    Only a confirmation page has a token, so nothing goes out without one."""
    message = message.replace("\r\n", "\n").strip()
    subject = " ".join(subject.split())  # one line: it is a mail header
    audience = broadcast_svc.Audience(
        roles=role, states=[s for s in state if s in _STATES], plans=plan, managers=manager,
        labels=label,
    )
    if step == "edit":
        return _page(request, viewer, session, message=message, subject=subject, audience=audience)
    if not message:
        error = _("Write a message first.")
    elif len(message) > broadcast_svc.MAX_LENGTH:
        error = _("The message is too long: %(n)d characters at most.") % {
            "n": broadcast_svc.MAX_LENGTH}
    elif len(subject) > broadcast_svc.MAX_SUBJECT:
        error = _("The subject is too long: %(n)d characters at most.") % {
            "n": broadcast_svc.MAX_SUBJECT}
    else:
        error = None
    users = broadcast_svc.recipients(session, audience)
    if error is None and not users:
        error = _("Nobody matches these filters.")
    if error:
        return _page(request, viewer, session, message=message, subject=subject,
                     audience=audience, error=error)
    if step != "send" or not token:
        return _confirm(request, viewer, session, message, subject, audience, users)
    # A second submit of the same page (double click, reload) must say so, even
    # if the recipients changed meanwhile.
    used = select(Broadcast).where(Broadcast.token == token)
    if session.exec(used).first() is not None:
        return _page(request, viewer, session, already_sent=True)
    if seen != _fingerprint(users):
        return _confirm(
            request, viewer, session, message, subject, audience, users,
            error=_("The recipients changed in the meantime: check them and confirm again."),
        )
    recipients = len(users)
    try:
        sent = broadcast_svc.broadcast(session, message, subject=subject, audience=audience,
                                       token=token)
    except IntegrityError:  # the other submit got there first
        session.rollback()
        return _page(request, viewer, session, already_sent=True)
    record = session.exec(used).one()
    failed = session.exec(
        select(func.count()).select_from(NotificationLog)
        .where(NotificationLog.broadcast_id == record.id)
        .where(NotificationLog.status == "failed")
    ).one()
    audit.record(
        session, viewer.id, "broadcast",
        detail={
            "recipients": recipients, "sent": sent, "failed": failed,
            "roles": [r.value for r in audience.roles], "states": audience.states,
            "plans": audience.plans, "managers": audience.managers,
            "labels": audience.labels,
        },
    )
    return _page(
        request, viewer, session,
        result={"recipients": recipients, "sent": sent, "failed": failed},
    )


@router.post("/broadcast/dismiss")
def broadcast_dismiss(
    id: int = Form(...),
    next: str = Form("/"),
    viewer: AppUser = Depends(require_user),
    session: Session = Depends(get_session),
):
    # Never past the newest banner: a bigger id would pre-dismiss future ones
    # (and past +-2**63 overflow SQLite). 0 = nothing dismissed.
    latest = session.exec(select(func.max(Broadcast.id))).one() or 0
    viewer.dismissed_broadcast_id = max(0, min(id, latest))
    session.add(viewer)
    session.commit()
    safe_next = safe_next_url(next, "/")
    return RedirectResponse(safe_next, status_code=303)

"""Notes, labels and the "friends and family" shortcut on one user."""
from fastapi import APIRouter, Depends, Form, HTTPException
from fastapi.responses import RedirectResponse
from sqlmodel import Session

from app.auth.deps import require_user
from app.db import get_session
from app.models import AppUser, Label, Role, UserNote
from app.permissions import Capability, has_capability
from app.security import safe_next_url
from app.services import access_service, audit, labels
from app.services import users as users_svc

router = APIRouter()

NOTE_MAX_LENGTH = 2000


def _managed(session: Session, actor: AppUser, user_id: int) -> AppUser:
    """The user, if the actor manages them: never oneself, never a peer."""
    target = session.get(AppUser, user_id)
    if target is None:
        raise HTTPException(status_code=404)
    if actor.role == Role.user or not users_svc.can_manage_user(actor, target):
        raise HTTPException(status_code=403)
    return target


def _back(user_id: int) -> RedirectResponse:
    return RedirectResponse(f"/users/{user_id}/subscription", status_code=303)


@router.post("/users/{user_id}/notes")
def add_note(
    user_id: int,
    text: str = Form(""),
    actor: AppUser = Depends(require_user),
    session: Session = Depends(get_session),
):
    target = _managed(session, actor, user_id)
    text = text.replace("\r\n", "\n").strip()[:NOTE_MAX_LENGTH]
    if text:
        session.add(UserNote(user_id=target.id, author_id=actor.id, text=text))
        session.commit()
        # What it says stays out of the activity log.
        audit.record(session, actor.id, "add_note", "app_user", user_id)
    return _back(user_id)


@router.post("/users/{user_id}/notes/{note_id}/delete")
def delete_note(
    user_id: int,
    note_id: int,
    actor: AppUser = Depends(require_user),
    session: Session = Depends(get_session),
):
    _managed(session, actor, user_id)
    note = session.get(UserNote, note_id)
    if note is not None and note.user_id == user_id:
        if actor.role == Role.moderator and note.author_id != actor.id:
            raise HTTPException(status_code=403)
        session.delete(note)
        session.commit()
        audit.record(session, actor.id, "delete_note", "app_user", user_id)
    return _back(user_id)


@router.post("/users/{user_id}/labels")
def add_label(
    user_id: int,
    name: str = Form(""),
    actor: AppUser = Depends(require_user),
    session: Session = Depends(get_session),
):
    target = _managed(session, actor, user_id)
    if labels.add(session, [target], name):
        audit.record(session, actor.id, "add_label", "app_user", user_id,
                     {"label": labels.clean_name(name)})
    return _back(user_id)


@router.post("/users/{user_id}/labels/{label_id}/remove")
def remove_label(
    user_id: int,
    label_id: int,
    actor: AppUser = Depends(require_user),
    session: Session = Depends(get_session),
):
    target = _managed(session, actor, user_id)
    label = session.get(Label, label_id)
    name = label.name if label else ""
    if labels.remove(session, [target], label):
        audit.record(session, actor.id, "remove_label", "app_user", user_id, {"label": name})
    return _back(user_id)


@router.post("/users/{user_id}/friends")
def add_to_friends(
    user_id: int,
    next: str = Form(""),
    actor: AppUser = Depends(require_user),
    session: Session = Depends(get_session),
):
    target = _managed(session, actor, user_id)
    if not has_capability(actor, Capability.change_plan_any):
        raise HTTPException(status_code=403)
    if target.is_active:
        access_service.add_to_friends(session, target, actor.id)
    return RedirectResponse(
        safe_next_url(next, f"/users/{user_id}/subscription"), status_code=303)

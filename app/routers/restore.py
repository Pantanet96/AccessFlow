"""Restore a backup (Settings > Backup and restore): pick or upload, check, confirm."""
from datetime import datetime

import anyio
from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlmodel import Session

from app.auth import throttle
from app.auth.deps import require_role
from app.auth.session import clear_session_cookie
from app.config import get_settings
from app.db import get_session
from app.i18n import gettext as _
from app.models import AppUser, Role
from app.security import verify_password
from app.services import backup, restore
from app.templating import templates

router = APIRouter(prefix="/settings/restore")

_admin = require_role(Role.superadmin)
_LIST = "/settings?group=backup"


def _page(request: Request, viewer: AppUser, name: str | None, error: str | None = None,
          status_code: int = 200):
    """The confirmation, or just what is wrong with the file."""
    ctx = {"current_user": viewer, "group": "backup", "name": name, "error": error, "info": None, "made_at": None}
    path = restore.source_path(name) if name else None
    if path is not None:
        try:
            info = restore.inspect(path)
            last = info["last_activity"]
            info["last_activity"] = datetime.fromisoformat(last) if last else None
            ctx["info"] = info
        except restore.RestoreError as exc:
            restore.discard(name)
            ctx["error"], status_code = _(restore.ERRORS[exc.code]), 400
        ctx["made_at"] = next((b["at"] for b in backup.list_backups() if b["name"] == name), None)
    return templates.TemplateResponse(request, "settings_restore.html", ctx,
                                      status_code=status_code)


@router.post("/upload", response_class=HTMLResponse)
def upload(request: Request, file: UploadFile = File(...), viewer: AppUser = Depends(_admin)):
    try:
        name = restore.stage(file.file)
    except restore.RestoreError as exc:
        return _page(request, viewer, None, _(restore.ERRORS[exc.code]), 507)
    return RedirectResponse(f"/settings/restore/{name}", status_code=303)


@router.get("/{name}", response_class=HTMLResponse)
def confirm(request: Request, name: str, viewer: AppUser = Depends(_admin)):
    if restore.source_path(name) is None:
        raise HTTPException(status_code=404)
    return _page(request, viewer, name)


@router.post("/{name}/cancel")
def cancel(name: str, viewer: AppUser = Depends(_admin)):
    restore.discard(name)
    return RedirectResponse(f"{_LIST}#backups", status_code=303)


@router.post("/{name}", response_class=HTMLResponse)
def run(
    request: Request,
    name: str,
    current_password: str = Form(""),
    viewer: AppUser = Depends(_admin),
    session: Session = Depends(get_session),
):
    path = restore.source_path(name)
    if path is None:
        raise HTTPException(status_code=404)
    # Same budget of guesses as the password change in the profile.
    keys = (f"pwchange:{viewer.id}",
            f"pw:{request.client.host if request.client else 'unknown'}")
    if (locked := throttle.check_locked(*keys)) is not None:
        return _page(request, viewer, name, _(
            "Too many attempts. Try again in about %(minutes)d minute(s)."
        ) % {"minutes": (locked + 59) // 60}, 429)
    if not viewer.password_hash:
        return _page(request, viewer, name,
                     _("This account has no password (Plex login only)."), 400)
    if not verify_password(current_password, viewer.password_hash):
        throttle.register_failure(*keys)
        return _page(request, viewer, name, _("Current password is incorrect."), 400)
    throttle.reset(*keys)
    viewer_id = viewer.id
    session.expunge_all()
    session.close()  # no transaction of ours on the database being replaced
    uploaded = restore.is_upload(name)
    try:
        restore.restore(path, actor_id=viewer_id, label=_("uploaded file") if uploaded else name)
    except restore.RestoreError as exc:
        return _page(request, viewer, name, _(restore.ERRORS[exc.code]), 409)
    restore.discard(name)
    _apply_settings(request.app)
    response = RedirectResponse("/login/local?restored=1", status_code=303)
    clear_session_cookie(response)
    return response


def _apply_settings(app) -> None:
    """What runs outside the requests must follow the restored settings too."""
    from app import scheduler

    for job_id in scheduler.JOB_IDS:
        scheduler.reschedule_job(job_id)
    if get_settings().enable_bot:
        from app.bot.runner import restart_bot

        anyio.from_thread.run(restart_bot, app)

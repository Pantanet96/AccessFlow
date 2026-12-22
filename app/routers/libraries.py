"""People × libraries table (admins)."""
from fastapi import APIRouter, BackgroundTasks, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlmodel import Session

from app.auth.deps import require_role
from app.db import get_session
from app.models import AppUser, Role
from app.services import library_table, plex_service
from app.templating import templates

router = APIRouter()

_admin = require_role(Role.superadmin, Role.admin)


@router.get("/libraries", response_class=HTMLResponse)
def libraries_page(
    request: Request,
    n: int | None = None,
    refused: int = 0,
    viewer: AppUser = Depends(_admin),
    session: Session = Depends(get_session),
):
    sections = plex_service.list_sections_safe()
    rows = library_table.rows(session, viewer, [s["title"] for s in sections]) if sections else []
    return templates.TemplateResponse(request, "libraries.html", {
        "current_user": viewer,
        "sections": sections,
        "rows": rows,
        "plans": sorted({r["plan"] for r in rows if r["plan"]}),
        "saved": n,
        "refused": refused,
    })


@router.post("/libraries")
def libraries_save(
    background: BackgroundTasks,
    change: list[str] = Form([]),
    viewer: AppUser = Depends(_admin),
    session: Session = Depends(get_session),
):
    """`change`: one "user id:library key:1 or 0" per ticked or cleared box."""
    sections = plex_service.list_sections_safe()
    titles = {s["key"]: s["title"] for s in sections}
    wanted: dict[int, dict[str, bool]] = {}
    for item in change:
        uid, _sep, rest = item.partition(":")
        key, _sep, on = rest.rpartition(":")
        if uid.isdigit() and key in titles and on in ("0", "1"):
            wanted.setdefault(int(uid), {})[titles[key]] = on == "1"
    changed, refused = library_table.change(session, viewer, wanted, list(titles.values()))
    if changed:
        background.add_task(library_table.send_to_plex, changed)
    return RedirectResponse(f"/libraries?n={len(changed)}&refused={refused}", status_code=303)

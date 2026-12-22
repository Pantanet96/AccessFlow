"""The instance's name and logo: the form in Settings > Appearance and the
pictures, which are public (the sign-in page and the home-screen icon use them)."""
from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from sqlmodel import Session

from app import branding
from app.db import get_session
from app.i18n import gettext as _
from app.models import AppUser
from app.routers.settings import _admin, _context
from app.services import audit, settings_store
from app.templating import templates

router = APIRouter()
_BACK = "/settings?group=aspetto"


@router.get("/brand/{kind}.png", include_in_schema=False)
def brand_image(kind: str, v: str = ""):
    found = branding.image(kind) if kind in branding.IMAGES else None
    if found is None:
        raise HTTPException(status_code=404)
    data, version = found
    cache = "public, max-age=31536000, immutable" if v == version else "no-cache"
    return Response(data, media_type="image/png", headers={"Cache-Control": cache})


@router.post("/settings/brand", response_class=HTMLResponse)
def save_brand(
    request: Request,
    app_name: str = Form(""),
    logo: UploadFile | None = File(None),
    icon: UploadFile | None = File(None),
    viewer: AppUser = Depends(_admin),
    session: Session = Depends(get_session),
):
    images = [f.file.read(branding.MAX_IMAGE_BYTES + 1) if f else b"" for f in (logo, icon)]
    if any(images) and not all(branding.valid_image(data) for data in images):
        return templates.TemplateResponse(
            request, "settings.html",
            _context(session, viewer, group="aspetto", app_name_typed=app_name,
                     error=_("This picture can't be used. Try another one, in PNG, JPG or WebP.")),
            status_code=400,
        )
    name = branding.clean_name(app_name)
    settings_store.set_value(session, "app_name", "" if name == branding.DEFAULT_NAME else name)
    if any(images):
        branding.save_images(session, *images)
    audit.record(session, viewer.id, "settings_brand",
                 detail={"name": branding.app_name(), "logo": bool(branding.image("logo"))})
    return RedirectResponse(_BACK, status_code=303)


@router.post("/settings/brand/remove-logo")
def remove_logo(viewer: AppUser = Depends(_admin), session: Session = Depends(get_session)):
    branding.delete_images(session)
    audit.record(session, viewer.id, "settings_brand",
                 detail={"name": branding.app_name(), "logo": False})
    return RedirectResponse(_BACK, status_code=303)

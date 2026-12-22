"""Push notifications: the service worker and the browsers a user turned on."""
from fastapi import APIRouter, Depends, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from pydantic import BaseModel
from sqlmodel import Session

from app.auth.deps import require_user
from app.db import get_session
from app.models import AppUser
from app.services import audit, push, push_texts
from app.templating import BASE_DIR

router = APIRouter()


@router.get("/sw.js", include_in_schema=False)
def service_worker():
    # From the root, not /static: a worker only controls pages below its path.
    return FileResponse(BASE_DIR / "static" / "sw.js", media_type="text/javascript",
                        headers={"Cache-Control": "no-cache"})


class Keys(BaseModel):
    p256dh: str
    auth: str


class Subscription(BaseModel):
    endpoint: str
    keys: Keys
    activate: bool = False
    replaces: str | None = None


class Endpoint(BaseModel):
    endpoint: str


_BROWSERS = (("Edg", "Edge"), ("OPR/", "Opera"), ("SamsungBrowser", "Samsung Internet"),
             ("Firefox", "Firefox"), ("FxiOS", "Firefox"), ("CriOS", "Chrome"),
             ("Chrome", "Chrome"), ("Safari", "Safari"))
_SYSTEMS = (("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android"),
            ("Windows", "Windows"), ("Macintosh", "Mac"), ("CrOS", "ChromeOS"),
            ("Linux", "Linux"))


def device_label(user_agent: str) -> str:
    """"Chrome · Android": enough to tell your own devices apart."""
    def first(table):
        return next((name for mark, name in table if mark in user_agent), None)

    system = first(_SYSTEMS)
    browser = first(_BROWSERS)
    if browser is None and system in ("iPhone", "iPad"):
        browser = "Safari"  # an app on the home screen drops "Safari" from its UA
    return " · ".join(x for x in (browser, system) if x) or "Browser"


@router.get("/push/key")
def push_key(user: AppUser = Depends(require_user), session: Session = Depends(get_session)):
    return JSONResponse({"key": push.public_key(session)}, headers={"Cache-Control": "no-store"})


@router.post("/push/devices")
def push_register(
    request: Request,
    data: Subscription,
    user: AppUser = Depends(require_user),
    session: Session = Depends(get_session),
):
    known = {d.endpoint for d in push.devices(session, user.id)}
    try:
        device = push.register(
            session, user, endpoint=data.endpoint, p256dh=data.keys.p256dh, auth=data.keys.auth,
            label=device_label(request.headers.get("user-agent", "")),
            activate=data.activate, replaces=data.replaces,
        )
    except push.Expired:
        return {"active": False, "expired": True}
    except ValueError:
        return JSONResponse({"active": False}, status_code=400)
    if device is None:
        return {"active": False}
    if data.activate and data.endpoint not in known:
        audit.record(session, user.id, "push_on", "app_user", user.id, {"device": device.label})
    return {"active": True, "id": device.id}


@router.post("/push/forget")
def push_forget(
    data: Endpoint,
    user: AppUser = Depends(require_user),
    session: Session = Depends(get_session),
):
    """This browser turns itself off (button, or signing out)."""
    if push.remove(session, user.id, endpoint=data.endpoint):
        audit.record(session, user.id, "push_off", "app_user", user.id)
    return {"active": False}


@router.post("/push/devices/{device_id}/remove")
def push_remove(
    device_id: int,
    user: AppUser = Depends(require_user),
    session: Session = Depends(get_session),
):
    if push.remove(session, user.id, device_id=device_id):
        audit.record(session, user.id, "push_off", "app_user", user.id)
    return RedirectResponse("/profile#push", status_code=303)


@router.post("/push/test")
def push_test(
    data: Endpoint,
    user: AppUser = Depends(require_user),
    session: Session = Depends(get_session),
):
    device = next((d for d in push.devices(session, user.id) if d.endpoint == data.endpoint), None)
    if device is None:
        return {"ok": False}
    try:
        ok = push.send_to_device(session, device, push_texts.payload("test", user.locale, {}))
    except push.PushError as exc:
        return {"ok": False, "error": str(exc)}
    return {"ok": ok}

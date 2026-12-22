"""Web Push: the browsers that agreed to notifications, and sending to them.

Standard protocol (RFC 8030/8291/8292), no third-party account: the server posts
an encrypted message to the push service of the browser's vendor, signed with
this install's own VAPID key.
"""
import base64
import hashlib
import json
import logging
import re
import threading
import time
from functools import lru_cache
from urllib.parse import urlsplit

import http_ece
import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from sqlalchemy import delete, update
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from app import branding, runtime_config
from app.models import AppUser, PushDevice
from app.services import settings_store

log = logging.getLogger("pum.push")

MAX_DEVICES = 10    # per user; the oldest gives way
TTL = 24 * 3600     # how long the service keeps it for a device that is off
TIMEOUT = 5.0
_KEY_SETTING = "push_vapid_private"
_PROJECT_URL = "https://github.com/Pantanet96/AccessFlow"

# The endpoint comes from the browser and the server connects to it: only the
# real push services, or any user could point it at the internal network.
_SERVICES = (
    (re.compile(r"(fcm\.googleapis\.com|jmt17\.google\.com)"), "Google"),
    (re.compile(r"([a-z0-9-]+\.)*push\.services\.mozilla\.com"), "Mozilla"),
    (re.compile(r"([a-z0-9-]+\.)*push\.apple\.com"), "Apple"),
    (re.compile(r"([a-z0-9-]+\.)+notify\.windows\.com"), "Microsoft"),
)


class PushError(Exception):
    """A send that failed. The text is stored and shown: never the endpoint."""


class Expired(Exception):
    """The browser offers a subscription its push service already dropped."""


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def service_name(endpoint: str) -> str | None:
    """Vendor of a push endpoint, None if it isn't one we accept."""
    try:
        url = urlsplit(endpoint)
        port = url.port
    except ValueError:
        return None
    if url.scheme != "https" or port not in (None, 443) or "@" in url.netloc:
        return None
    host = url.hostname or ""
    return next((name for rx, name in _SERVICES if rx.fullmatch(host)), None)


# ---- VAPID key (one per install, encrypted in the settings store) ----

_key_lock = threading.Lock()


@lru_cache(maxsize=2)
def _load_key(private: str) -> tuple[ec.EllipticCurvePrivateKey, str]:
    key = ec.derive_private_key(int.from_bytes(_unb64(private), "big"), ec.SECP256R1())
    raw = key.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    return key, _b64(raw)


def _current_key(session: Session) -> tuple[ec.EllipticCurvePrivateKey, str] | None:
    private = settings_store.get_value(session, _KEY_SETTING)
    return _load_key(private) if private else None


def public_key(session: Session) -> str:
    """The key browsers subscribe with; created the first time it is needed."""
    with _key_lock:
        current = _current_key(session)
        if current is None:
            number = ec.generate_private_key(ec.SECP256R1()).private_numbers().private_value
            settings_store.set_value(session, _KEY_SETTING, _b64(number.to_bytes(32, "big")))
            current = _current_key(session)
        return current[1]


def _key_id(public: str) -> str:
    return hashlib.sha256(public.encode()).hexdigest()[:16]


def _authorization(key: ec.EllipticCurvePrivateKey, public: str, endpoint: str) -> str:
    url = urlsplit(endpoint)
    base = runtime_config.public_base_url()
    claims = {
        "aud": f"https://{url.hostname}",
        "exp": int(time.time()) + 12 * 3600,
        # Contact the push service asks for: the site, never a personal address.
        "sub": base if base.lower().startswith("https://") else _PROJECT_URL,
    }
    head = _b64(json.dumps({"typ": "JWT", "alg": "ES256"}).encode())
    signed = f"{head}.{_b64(json.dumps(claims).encode())}"
    r, s = decode_dss_signature(key.sign(signed.encode(), ec.ECDSA(hashes.SHA256())))
    signature = _b64(r.to_bytes(32, "big") + s.to_bytes(32, "big"))
    return f"vapid t={signed}.{signature}, k={public}"


# ---- Devices ----

def _find(session: Session, endpoint: str) -> PushDevice | None:
    return session.exec(select(PushDevice).where(PushDevice.endpoint == endpoint)).first()


def _check(endpoint: str, p256dh: str, auth: str) -> None:
    if len(endpoint) > 2000 or service_name(endpoint) is None:
        raise ValueError("endpoint")
    # Raises ValueError on anything that isn't a point of the curve.
    ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), _unb64(p256dh))
    if len(_unb64(auth)) != 16:
        raise ValueError("auth")


def register(session: Session, user: AppUser, *, endpoint: str, p256dh: str, auth: str,
             label: str = "", activate: bool = False,
             replaces: str | None = None) -> PushDevice | None:
    """Store or refresh a browser. ValueError if the data isn't valid, Expired if
    it has to subscribe again first.

    activate -> the person pressed the button. Without it this is the browser
    checking in on its own: it wakes up a device still on their list, and gets
    None if they removed it. replaces -> its previous endpoint, if it changed.
    """
    _check(endpoint, p256dh, auth)
    device = _find(session, endpoint)
    if device is not None and device.user_id != user.id and not activate:
        return None  # same browser, now someone else's until this user asks
    if device is not None and device.gone:
        raise Expired
    if device is None and replaces:
        device = _find(session, replaces)
        if device is not None and device.user_id != user.id:
            device = None
    if device is None:
        if not activate:
            return None
        device = PushDevice(user_id=user.id, endpoint=endpoint, p256dh="", auth="", key_id="")
    device.user_id = user.id
    device.endpoint, device.p256dh, device.auth = endpoint, p256dh, auth
    device.key_id = _key_id(public_key(session))
    device.label = label or device.label
    device.paused = device.gone = False
    session.add(device)
    try:
        session.commit()
    except IntegrityError:  # two tabs at once: the other one stored it
        session.rollback()
        return _find(session, endpoint)
    session.refresh(device)
    old = session.exec(
        select(PushDevice).where(PushDevice.user_id == user.id, PushDevice.id != device.id)
        .order_by(PushDevice.id.desc()).offset(MAX_DEVICES - 1)
    ).all()
    for extra in old:
        session.delete(extra)
    session.commit()
    session.refresh(device)
    return device


def devices(session: Session, user_id: int) -> list[PushDevice]:
    return list(session.exec(
        select(PushDevice).where(PushDevice.user_id == user_id).order_by(PushDevice.id)
    ).all())


def remove(session: Session, user_id: int, *, device_id: int | None = None,
           endpoint: str | None = None) -> bool:
    """Forget one device of this user (someone else's is left alone)."""
    device = session.get(PushDevice, device_id) if device_id else _find(session, endpoint or "")
    if device is None or device.user_id != user_id:
        return False
    session.delete(device)
    session.commit()
    return True


def pause_all(session: Session, user_id: int) -> None:
    """No commit: goes with the change that logs the user out everywhere."""
    session.exec(update(PushDevice).where(PushDevice.user_id == user_id).values(paused=True))


def remove_all(session: Session, user_id: int) -> None:
    """No commit, same as pause_all."""
    session.exec(delete(PushDevice).where(PushDevice.user_id == user_id))


def _active(session: Session):
    current = _current_key(session)
    return (
        select(PushDevice).where(PushDevice.paused.is_(False), PushDevice.gone.is_(False))
        .where(PushDevice.key_id == (_key_id(current[1]) if current else ""))
    )


def reachable(session: Session) -> set[int]:
    """Ids of the users with at least one device that can get a push now."""
    return {d.user_id for d in session.exec(_active(session)).all()}


# ---- Sending ----

def send_to_device(session: Session, device: PushDevice, payload: dict) -> bool:
    """False if the device is gone (now marked); PushError on any other failure."""
    key, public = _current_key(session)
    service = service_name(device.endpoint)
    if service is None:
        raise PushError("unknown push service")
    if icon := branding.image_url("icon"):
        payload = {**payload, "icon": icon}
    body = http_ece.encrypt(
        json.dumps(payload, ensure_ascii=False).encode(),
        private_key=ec.generate_private_key(ec.SECP256R1()),
        dh=_unb64(device.p256dh), auth_secret=_unb64(device.auth), version="aes128gcm",
    )
    try:
        resp = httpx.post(
            device.endpoint, content=body, timeout=TIMEOUT, follow_redirects=False,
            headers={
                "Authorization": _authorization(key, public, device.endpoint),
                "Content-Encoding": "aes128gcm",
                "Content-Type": "application/octet-stream",
                "TTL": str(TTL),
            },
        )
    except httpx.HTTPError as exc:
        # Type only: the message can carry the endpoint.
        raise PushError(f"{service}: {type(exc).__name__}") from None
    if resp.status_code in (404, 410):
        device.gone = True
        session.add(device)
        session.commit()
        return False
    if not resp.is_success:
        raise PushError(f"{service}: HTTP {resp.status_code}")
    return True


def send_to_user(session: Session, user_id: int, payload: dict) -> bool:
    """True if at least one device took it, False if there is none left to try.
    PushError only when nobody got it and something actually failed."""
    sent, error = False, None
    for device in session.exec(_active(session).where(PushDevice.user_id == user_id)).all():
        try:
            sent = send_to_device(session, device, payload) or sent
        except PushError as exc:
            log.warning("push failed (user=%s, device=%s): %s", user_id, device.id, exc)
            error = exc
    if error is not None and not sent:
        raise error
    return sent

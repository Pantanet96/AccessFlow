"""The name and logo of this installation (Settings > Appearance).

Both live in the database, so they are in the backups. The name replaces
"AccessFlow" where people using the instance read it; pages about the software
itself (Settings, the footer, restore errors) keep the real one.
"""
import base64
import hashlib
import re

from sqlmodel import Session

from app import runtime_config
from app.db import engine
from app.services import settings_store

DEFAULT_NAME = "AccessFlow"
MAX_NAME = 30
# Both drawn by the browser (static/brand.js) from the picture that was picked:
# "logo" on transparent, "icon" with a background and a margin, because phones
# crop home-screen icons.
IMAGES = ("logo", "icon")
IMAGE_SIDE = 512
MAX_IMAGE_BYTES = 1_500_000

_VOWEL = re.compile(r"[aeiouhàâäáãéèêëíîïóôöõúùûü]", re.IGNORECASE)


def custom_name() -> str:
    """"" when nobody chose one."""
    return runtime_config._cached("app_name", lambda: _load("app_name"))


def app_name() -> str:
    return custom_name() or DEFAULT_NAME


def _load(key: str) -> str:
    with Session(engine) as session:
        return settings_store.get_value(session, key) or ""


def clean_name(raw: str) -> str:
    """One line, no control characters and none of the two that would open a
    tag in an email template."""
    text = "".join(c for c in raw if c.isprintable() and c not in "<>")
    return " ".join(text.split())[:MAX_NAME].strip()


def branded(text: str) -> str:
    """`text` (already translated) with this instance's name in it."""
    name = custom_name()
    if not name:
        return text
    if not _VOWEL.match(name):
        text = re.sub(r"\b([Dd])['’]AccessFlow", r"\1e AccessFlow", text)  # French
    if not name[0] in "aA":
        text = re.sub(r"\b([Aa])d AccessFlow", r"\1 AccessFlow", text)  # Italian
    return text.replace(DEFAULT_NAME, name)


# ---- images ----

def valid_image(data: bytes) -> bool:
    """A whole PNG of the size brand.js makes. Whoever sends anything else is
    not using the page."""
    return (
        len(data) <= MAX_IMAGE_BYTES
        and data.startswith(b"\x89PNG\r\n\x1a\n") and data[12:16] == b"IHDR"
        and data[16:24] == IMAGE_SIDE.to_bytes(4, "big") * 2
        and data[-8:-4] == b"IEND"
    )


def _load_image(kind: str) -> tuple[bytes, str] | None:
    raw = _load(f"brand_{kind}")
    if not raw:
        return None
    data = base64.b64decode(raw)
    return data, hashlib.sha256(data).hexdigest()[:12]


def image(kind: str) -> tuple[bytes, str] | None:
    """(PNG, version), or None while the built-in logo is in use."""
    return runtime_config._cached(f"brand_{kind}", lambda: _load_image(kind))


def image_url(kind: str) -> str:
    """Address that changes with the picture, or "" for the built-in one."""
    found = image(kind)
    return f"/brand/{kind}.png?v={found[1]}" if found else ""


def save_images(session: Session, logo: bytes, icon: bytes) -> None:
    for kind, data in (("logo", logo), ("icon", icon)):
        settings_store.set_value(session, f"brand_{kind}", base64.b64encode(data).decode())


def delete_images(session: Session) -> None:
    for kind in IMAGES:
        settings_store.delete_value(session, f"brand_{kind}")

"""Ask for the password again before something that outlives the session."""
from fastapi import Request

from app.auth import throttle
from app.i18n import gettext as _
from app.models import AppUser
from app.security import verify_password


def password_problem(request: Request, viewer: AppUser, password: str) -> tuple[str, int] | None:
    """None if `password` is the viewer's, else (message, HTTP status).
    Same budget of guesses as the password change in the profile."""
    keys = (f"pwchange:{viewer.id}",
            f"pw:{request.client.host if request.client else 'unknown'}")
    if (locked := throttle.check_locked(*keys)) is not None:
        return _("Too many attempts. Try again in about %(minutes)d minute(s).") % {
            "minutes": (locked + 59) // 60}, 429
    if not viewer.password_hash:
        return _("This account has no password (Plex login only)."), 400
    if not verify_password(password, viewer.password_hash):
        throttle.register_failure(*keys)
        return _("Current password is incorrect."), 400
    throttle.reset(*keys)
    return None

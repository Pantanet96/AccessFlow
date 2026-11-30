"""Per-user status shown on the Users list and the user detail page.

Pure functions: no DB access, so the list (many users) and the detail page
(one user) agree on what "expiring", "suspended" or "staff" mean.
"""
from datetime import date, datetime

from app.models import AppUser, Role, local_date

SOON_DAYS = 7

# Background tones for initials avatars: theme tokens only, so the three
# themes recolor them. Picked by user id, so a user keeps their color.
AVATAR_TONES = (
    "primary", "secondary", "tertiary", "status-active", "status-suspended", "outline",
)

# Existing badge classes, reused so the pills follow the theme like the
# rest of the app.
STATE_BADGE = {
    "active": "badge--active",
    "soon": "badge--suspended",
    "suspended": "badge--suspended",
    "expired": "badge--expired",
    "off": "badge--cancelled",
    "staff": "badge--cancelled",
    "none": "badge--cancelled",
}


def expiry_meta(start_at: datetime | None, expiry_at: datetime | None, today: date) -> dict:
    """Category, days left and remaining share (0-100) of a subscription."""
    if expiry_at is None:
        return {"cat": "unlimited", "days_left": None, "pct": 100}
    end = local_date(expiry_at)
    days_left = (end - today).days
    if days_left < 0:
        cat = "expired"
    elif days_left <= SOON_DAYS:
        cat = "soon"
    else:
        cat = "later"
    pct = 0
    if start_at is not None:
        total = (end - local_date(start_at)).days
        if total > 0:
            pct = max(0, min(100, round(days_left * 100 / total)))
    return {"cat": cat, "days_left": days_left, "pct": pct}


def user_state(user: AppUser, info: dict | None) -> str:
    """One state per user, most severe first (same precedence as the old card)."""
    if not user.is_active:
        return "off"
    if user.access_suspended:
        return "suspended"
    if info:
        if not info["_active"] or info["cat"] == "expired":
            return "expired"
        if info["cat"] == "soon":
            return "soon"
        return "active"
    return "none" if user.role == Role.user else "staff"


def kpi_counts(states: list[str], roles: list[Role]) -> dict:
    clients = sum(1 for r in roles if r == Role.user)
    return {
        "total": len(states),
        "active": states.count("active"),
        "soon": states.count("soon"),
        "attention": states.count("expired") + states.count("suspended"),
        "clients": clients,
        "staff": len(roles) - clients,
    }


def initials(name: str | None) -> str:
    parts = (name or "").split()
    if not parts:
        return "?"
    return "".join(p[0] for p in parts[:2]).upper()


def avatar_tone(user_id: int) -> str:
    return AVATAR_TONES[user_id % len(AVATAR_TONES)]

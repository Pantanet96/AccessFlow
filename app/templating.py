"""Shared Jinja2Templates instance (i18n installed)."""
from pathlib import Path
from urllib.parse import parse_qsl, urlencode

from fastapi.templating import Jinja2Templates
from starlette.routing import Match

from app import __version__, i18n
from app.i18n import N_, gettext as _, install_jinja_i18n
from app.models import to_local

BASE_DIR = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))
install_jinja_i18n(templates)

# App version, available to every template as {{ app_version }} (see base.html footer).
templates.env.globals["app_version"] = __version__


def _currency() -> dict:
    # Lazy import: runtime_config -> db/settings_store, none of which import this
    # module, but keep it out of the top-level import graph to be safe.
    from app import runtime_config
    return runtime_config.currency()


def _color_theme() -> str:
    # Lazy import, same reasoning as _currency() above.
    from app import runtime_config
    return runtime_config.color_theme()


def _theme_background() -> str:
    from app import runtime_config
    return runtime_config.theme_background()


def _fmt_money(value: float) -> str:
    c = _currency()
    n = i18n.decimal(value, i18n.get_current_locale())
    sym, pos = c["symbol"], c["position"]
    if not sym:  # "no currency" option: bare number
        return n
    return f"{sym}{n}" if pos == "prefix" else f"{n} {sym}"


def _euros(cents) -> str:  # name kept for existing `| euros` call sites
    if cents is None:
        return "—"
    return _fmt_money(cents / 100)


def _money(amount) -> str:  # value already in major units (e.g. amount_eur)
    if amount is None:
        return "—"
    return _fmt_money(float(amount))


# Stored datetimes are naive UTC; people read the app's wall clock (settings.tz),
# the same one the reminder mails already use.
# Dates are written the way the viewer's language does.
def _date(value) -> str:
    return i18n.format_day(to_local(value), i18n.get_current_locale()) if value else "∞"


def _datetime(value) -> str:
    return f"{_date(value)} {to_local(value):%H:%M}" if value else "—"


def _clock(value) -> str:
    """Just the time, where the day is already written above."""
    return f"{to_local(value):%H:%M}" if value else "—"


def _isodate(value) -> str:
    """For <input type="date">, which takes nothing but ISO."""
    return to_local(value).strftime("%Y-%m-%d") if value else ""


def _localize(value) -> str:
    """For a date or month that is already ISO text."""
    return i18n.localize_iso(value, i18n.get_current_locale())


def _active_broadcast(current_user):
    """Latest broadcast (role-matched) the given user hasn't dismissed yet, or
    None. Runs on every page render for a logged-in user, so it opens its own
    short-lived session rather than threading one through every route."""
    if current_user is None:
        return None
    from sqlalchemy import or_
    from sqlmodel import Session, select

    from app.db import engine
    from app.models import Broadcast

    with Session(engine) as session:
        stmt = (
            select(Broadcast)
            .where(Broadcast.id > (current_user.dismissed_broadcast_id or 0))
            .where(or_(Broadcast.only_role.is_(None), Broadcast.only_role == current_user.role))
            .where(or_(Broadcast.recipient_ids.is_(None),
                       Broadcast.recipient_ids.contains(f",{current_user.id},")))
            .order_by(Broadcast.id.desc())
        )
        return session.exec(stmt).first()


def _viewings_on() -> bool:
    from app import runtime_config
    return bool(runtime_config.viewings_config()["source"])


_BOTTOM_NAV_PRIMARY = {"/users", "/requests", "/reports", "/profile"}


def nav_items(u) -> list[tuple[str, str, str]]:
    """Ordered (href, icon, label) tuples for a user's nav — shared by the
    desktop sidebar (always flat) and the mobile bottom-nav (flat, or split
    into primary/overflow above a role-item-count threshold). Excludes
    Logout, which is a POST form rendered separately by both callers."""
    from app.models import Role

    items: list[tuple[str, str, str]] = []
    if u.role != Role.user:
        items.append(("/users", "group", _("Users")))
        items.append(("/requests", "inventory_2", _("Collect")))
        if u.role in (Role.superadmin, Role.admin):
            items += [
                ("/libraries", "video_library", _("Libraries")),
                ("/invites", "mail", _("Invites")),
                ("/broadcast", "campaign", _("Broadcast")),
                ("/reports", "bar_chart", _("Reports")),
                *([("/appreciation", "favorite", _("Appreciation"))] if _viewings_on() else []),
                ("/audit", "history", _("Audit log")),
            ]
        if u.role == Role.superadmin:
            items.append(("/plans", "checklist", _("Plans")))
        if u.role == Role.moderator:
            items.append(("/audit?tab=notifications", "notifications", _("Sent notifications")))
    else:
        items.append((f"/users/{u.id}/subscription", "account_circle", _("My subscription")))
    items.append(("/profile", "person", _("Profile")))
    if u.role == Role.superadmin:
        items.append(("/settings", "settings", _("Settings")))
    return items


def nav_primary(u) -> list[tuple[str, str, str]]:
    """Bottom-nav only: items that stay directly visible even when the role
    has enough items to trigger the "Altro" overflow (see nav_overflow)."""
    return [it for it in nav_items(u) if it[0] in _BOTTOM_NAV_PRIMARY]


def nav_overflow(u) -> list[tuple[str, str, str]]:
    """Bottom-nav only: items that move under "Altro" for roles with more
    than 5 total nav items (4 primary + Logout counts as the 5th)."""
    return [it for it in nav_items(u) if it[0] not in _BOTTOM_NAV_PRIMARY]


_NAV_GROUPS = (
    (lambda: _("Management"), ("/users", "/requests", "/libraries", "/invites", "/plans")),
    (lambda: _("Activity"), ("/broadcast", "/reports", "/appreciation", "/audit")),
    (lambda: _("System"), ("/settings",)),
)


def nav_groups(u) -> list[tuple[str, list[tuple[str, str, str]]]]:
    """Desktop sidebar only: nav_items() in titled groups, [(title, items)].
    Profile is left out (it lives in the topbar's account menu, with Sign
    out); an item no group claims comes first, under an empty title."""
    items = [it for it in nav_items(u) if it[0] != "/profile"]
    groups, claimed = [], set()
    for title, hrefs in _NAV_GROUPS:
        found = [it for h in hrefs for it in items if it[0].split("?")[0] == h]
        if found:
            groups.append((title(), found))
            claimed.update(it[0] for it in found)
    rest = [it for it in items if it[0] not in claimed]
    return ([("", rest)] if rest else []) + groups


# The Settings menu: (group, ((section, icon, label), ...)). The section is the
# ?group= of its page, and names its template in templates/settings/.
_SETTINGS_NAV = (
    (N_("General"), (
        ("aspetto", "palette", N_("Appearance")),
        ("valuta", "payments", N_("Currency")),
        ("indirizzo", "public", N_("Public address")),
    )),
    (N_("Servers"), (
        ("plex", "live_tv", "Plex"),
        ("richieste", "movie_filter", N_("Requests (Seerr)")),
        ("visioni", "favorite", N_("Viewings")),
    )),
    (N_("Notifications"), (
        ("email", "mail", "Email"),
        ("telegram", "send", "Telegram"),
        ("modelli", "edit_note", N_("Templates")),
        ("promemoria", "notifications_active", N_("Reminders and digest")),
    )),
    (N_("Security"), (
        ("accesso", "admin_panel_settings", N_("Local login")),
        ("chiave", "key", N_("Encryption key")),
    )),
    (N_("Data"), (
        ("backup", "database", N_("Backup and restore")),
        ("storico", "auto_delete", N_("History retention")),
    )),
    (N_("Automation"), (
        ("jobs", "schedule", "Jobs"),
        ("api", "api", "API"),
    )),
)
# "modelli" has a page of its own, with a language in the address.
SETTINGS_SECTIONS = tuple(
    slug for _title, items in _SETTINGS_NAV for slug, _icon, _label in items if slug != "modelli"
)


def settings_nav() -> list[tuple[str, list[tuple[str, str, str, str]]]]:
    """[(group title, [(section, href, icon, label)])] in the viewer's language."""
    return [
        (_(title), [
            (slug, "/settings/templates" if slug == "modelli" else f"/settings?group={slug}",
             icon, _(label))
            for slug, icon, label in items
        ])
        for title, items in _SETTINGS_NAV
    ]


templates.env.globals["settings_nav"] = settings_nav


def language_url(request, group: str | None = None) -> str:
    """This page, up to a "locale=" for the language menu to complete.

    A page that answers a form (Telegram test, a rejected save) has an address
    that only takes POST, and opening it again is a 405: there it is the
    settings section (`group`), or the nearest page above that opens."""
    path = request.url.path
    if request.method != "POST":
        query = [(k, v) for k, v in request.query_params.multi_items() if k != "locale"]
    elif group:
        path, _sep, raw = next(
            href for _title, items in settings_nav() for slug, href, _i, _l in items if slug == group
        ).partition("?")
        query = parse_qsl(raw)
    else:
        query = []
        while path != "/" and not any(
            r.matches({**request.scope, "method": "GET", "path": path})[0] is Match.FULL
            for r in request.app.routes
        ):
            path = path.rsplit("/", 1)[0] or "/"
    return f"{path}?{urlencode([*query, ('locale', '')])}"


templates.env.globals["language_url"] = language_url
templates.env.globals["nav_items"] = nav_items
templates.env.globals["nav_groups"] = nav_groups
templates.env.globals["nav_primary"] = nav_primary
templates.env.globals["nav_overflow"] = nav_overflow
templates.env.globals["active_broadcast"] = _active_broadcast


def _security_warnings(current_user) -> dict:
    """What the superadmin still has to fix about their own login."""
    if current_user is None or current_user.role.value != "superadmin":
        return {}
    from sqlmodel import Session

    from app.auth import mfa
    from app.db import engine
    from app.seed import initial_password_file

    mfa_off = False
    if current_user.password_hash:
        with Session(engine) as s:
            mfa_off = not mfa.enabled(s, current_user.id)
    return {
        "weak_password": current_user.password_weak,
        "initial_file": initial_password_file().exists(),
        "mfa_off": mfa_off,
    }


templates.env.globals["security_warnings"] = _security_warnings
templates.env.filters["euros"] = _euros
templates.env.filters["money"] = _money
templates.env.filters["date"] = _date
templates.env.filters["datetime"] = _datetime
templates.env.filters["clock"] = _clock
templates.env.filters["isodate"] = _isodate
templates.env.filters["localize"] = _localize
# Currency code (e.g. "USD", "" when none) for labels/chart/CSV headers.
templates.env.globals["currency_code"] = lambda: _currency()["code"]
# Selected color theme (runtime_config.COLOR_THEMES), written onto
# <html data-theme="..."> in base.html so every page (not just Settings)
# picks up the SuperAdmin's chosen palette.
templates.env.globals["color_theme"] = _color_theme
templates.env.globals["theme_background"] = _theme_background

# The instance's own name and logo (Settings > Appearance).
from app import branding as _branding  # noqa: E402

templates.env.globals["app_name"] = _branding.app_name
templates.env.globals["custom_name"] = _branding.custom_name
templates.env.globals["brand_url"] = _branding.image_url
templates.env.filters["branded"] = _branding.branded

# Users list + user detail: avatars and state pills (app/templates/users/_ui.html).
from app.services import user_status as _user_status  # noqa: E402

templates.env.globals["user_initials"] = _user_status.initials
templates.env.globals["avatar_tone"] = _user_status.avatar_tone
templates.env.globals["STATE_BADGE"] = _user_status.STATE_BADGE

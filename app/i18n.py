"""Minimal i18n: locale detection + gettext, per-request via contextvar.

Catalogs live in app/translations/<locale>/LC_MESSAGES/messages.mo.
Until catalogs are compiled, NullTranslations returns the source string,
so the app works with English source strings out of the box.

Uses stdlib gettext, not babel.support: Babel is only needed at build time to
compile .po -> .mo (pybabel), and keeping it out of the runtime image drops
~33MB of CLDR locale-data the app never reads.
"""
import contextvars
import gettext as _gettext
import re
from datetime import date
from pathlib import Path

from app.config import get_settings

# In the order the language menus list them, each named in its own language.
LANGUAGES = {
    "it": "Italiano",
    "en": "English",
    "fr": "Français",
    "de": "Deutsch",
    "es": "Español",
    "pt": "Português",
}
LOCALES = tuple(LANGUAGES)
_DAY_FORMATS = {
    "it": "%d-%m-%Y",
    "fr": "%d/%m/%Y",
    "de": "%d.%m.%Y",
    "es": "%d/%m/%Y",
    "pt": "%d/%m/%Y",
}
_ISO_DAY = re.compile(r"[0-9]{4}-[0-9]{2}(-[0-9]{2})?")
_TRANS_DIR = Path(__file__).resolve().parent / "translations"
_current_locale: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "locale", default=None
)
_cache: dict[str, _gettext.NullTranslations] = {}


def _load(locale: str) -> _gettext.NullTranslations:
    if locale not in _cache:
        # fallback=True -> NullTranslations (source strings) if the .mo is missing.
        _cache[locale] = _gettext.translation(
            "messages", str(_TRANS_DIR), languages=[locale], fallback=True
        )
    return _cache[locale]


def detect_locale(request) -> str:
    query = request.query_params.get("locale")
    if query in LOCALES:
        return query
    cookie = request.cookies.get("locale")
    if cookie in LOCALES:
        return cookie
    accept = request.headers.get("accept-language", "")
    for part in accept.split(","):
        code = part.split(";")[0].strip()[:2].lower()
        if code in LOCALES:
            return code
    return get_settings().default_locale


def set_current_locale(locale: str) -> None:
    _current_locale.set(locale)


def get_current_locale() -> str:
    return _current_locale.get() or get_settings().default_locale


def gettext(message: str) -> str:
    return _load(get_current_locale()).gettext(message)


def pgettext(context: str, message: str) -> str:
    """For an English word that needs different words elsewhere: "Paid" is a
    settled renewal ("Pagato") and also a type of plan ("A pagamento")."""
    return _load(get_current_locale()).pgettext(context, message)


def translate(message: str, locale: str) -> str:
    """In a given language, for messages to someone other than the viewer."""
    return _load(locale).gettext(message)


def format_day(day, locale: str) -> str:
    return day.strftime(_DAY_FORMATS.get(locale, "%Y-%m-%d"))


def decimal(value: float, locale: str) -> str:
    """5.0 -> "5,00", or "5.00" in English."""
    text = f"{value:.2f}"
    return text if locale == "en" else text.replace(".", ",")


def localize_iso(value, locale: str) -> str:
    """"2026-07-22" (or the month "2026-07") as people write it in `locale`.
    Anything else comes back unchanged, so it is safe on any text."""
    text = str(value)
    if not _ISO_DAY.fullmatch(text):
        return text
    month_only = len(text) == 7
    try:
        day = date.fromisoformat(text + "-01" if month_only else text)
    except ValueError:
        return text  # 2026-13-99
    if month_only:
        return day.strftime(_DAY_FORMATS[locale][3:]) if locale in _DAY_FORMATS else text
    return format_day(day, locale)


def N_(message: str) -> str:
    """Mark a literal for extraction without translating it here.

    `pybabel extract` only sees string literals sitting inside a gettext call.
    Copy that is stored first and translated later -- a label dict keyed by
    action, an enum value rendered as `_(value|capitalize)` -- is invisible to
    it, so those strings never reach the catalog and fall back to English
    forever. Wrapping the literal at its definition puts it in messages.pot;
    the `_()` at the point of use still does the actual lookup, once the
    request's locale is known. `N_` is one of Babel's default keywords, so no
    extra flag is needed on the extract command.
    """
    return message


# Enum values the templates translate dynamically -- `_(status|capitalize)` in
# index.html and subscriptions/detail.html. Nothing reads this tuple: it exists
# so the extractor can see the literals.
STATUS_LABELS = (
    N_("Active"),
    N_("Suspended"),
    N_("Expired"),
    N_("Cancelled"),
    N_("Pending"),
    N_("Paid"),
)


def install_jinja_i18n(templates) -> None:
    templates.env.globals["_"] = gettext
    templates.env.globals["pgettext"] = pgettext
    templates.env.globals["get_locale"] = get_current_locale
    templates.env.globals["languages"] = LANGUAGES

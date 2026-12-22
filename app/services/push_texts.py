"""What a push says and which page it opens.

Read on a locked screen by whoever holds the phone: no amounts, notes, emails or
error details. Fixed copy, unlike the email/Telegram templates.
"""
from datetime import date

from app.i18n import format_day

BROADCAST_CHARS = 200

_TEXTS = {
    "it": {
        "test": ("Notifica di prova", "Le notifiche funzionano su questo dispositivo."),
        "soon": ("Scadenza vicina", "Il tuo abbonamento scade tra {days} giorni ({expiry})."),
        "tomorrow": ("Scadenza vicina", "Il tuo abbonamento scade domani."),
        "today": ("Abbonamento in scadenza", "Il tuo abbonamento scade oggi."),
        "overdue": ("Abbonamento scaduto", "Il tuo abbonamento è scaduto il {expiry}."),
        "suspended": ("Accesso sospeso", "Il tuo abbonamento è scaduto il {expiry}: rinnova "
                                         "per riattivare l'accesso."),
        "user_renewal_paid": ("Rinnovo confermato", "Il tuo abbonamento ora scade il {expiry}."),
        "manager_renewal_request": ("Richiesta di rinnovo", "{user_name} ha chiesto un rinnovo."),
        "manager_digest": ("Riepilogo incassi", "Utenti da incassare: {count}."),
        "manager_trial_removal": ("Prova scaduta", "La prova di {user_name} è scaduta: "
                                                   "è ancora sul server Plex."),
        "job_failed": ("Lavoro automatico non riuscito", "{job}: non riuscito."),
        "job_partial": ("Lavoro automatico con problemi", "{job}: completato con problemi."),
        "broadcast": ("Comunicazione", "{message}"),
    },
    "en": {
        "test": ("Test notification", "Notifications work on this device."),
        "soon": ("Expiring soon", "Your subscription expires in {days} days ({expiry})."),
        "tomorrow": ("Expiring soon", "Your subscription expires tomorrow."),
        "today": ("Subscription expiring", "Your subscription expires today."),
        "overdue": ("Subscription expired", "Your subscription expired on {expiry}."),
        "suspended": ("Access suspended", "Your subscription expired on {expiry}: renew "
                                          "to get access back."),
        "user_renewal_paid": ("Renewal confirmed", "Your subscription now expires on {expiry}."),
        "manager_renewal_request": ("Renewal request", "{user_name} asked for a renewal."),
        "manager_digest": ("Collection digest", "Users to collect from: {count}."),
        "manager_trial_removal": ("Trial expired", "{user_name}'s trial has expired: "
                                                   "still on the Plex server."),
        "job_failed": ("Background job failed", "{job}: failed."),
        "job_partial": ("Background job with problems", "{job}: finished with problems."),
        "broadcast": ("Announcement", "{message}"),
    },
}

_URLS = {
    "manager_renewal_request": "/requests",
    "manager_trial_removal": "/users/{user_id}/subscription",
    "job_failed": "/settings?group=jobs",
    "job_partial": "/settings?group=jobs",
    "test": "/profile#push",
}


def _date(iso: str, locale: str) -> str:
    try:
        return format_day(date.fromisoformat(iso), locale)
    except ValueError:
        return iso


def _variant(type_: str, ctx: dict) -> str:
    if type_ not in ("user_expiry", "user_overdue"):
        return type_
    if ctx["days"] < 0:
        return "suspended" if ctx["suspended"] else "overdue"
    return {0: "today", 1: "tomorrow"}.get(ctx["days"], "soon")


def payload(type_: str, locale: str, ctx: dict) -> dict:
    """{title, body, url} from the same context the other channels get."""
    locale = locale if locale in _TEXTS else "en"
    values = {**ctx, "expiry": _date(str(ctx.get("expiry_date", "")), locale)}
    if "message" in values:
        text = " ".join(values["message"].split())
        if len(text) > BROADCAST_CHARS:
            text = text[:BROADCAST_CHARS].rstrip() + "…"
        values["message"] = text
    variant = _variant(type_, ctx)
    title, body = _TEXTS[locale][variant]
    return {"title": title, "body": body.format(**values),
            "url": _URLS.get(variant, "/").format(**values)}

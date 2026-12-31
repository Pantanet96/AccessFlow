"""SuperAdmin settings: connect Plex (OAuth + server pick), SMTP, Telegram."""
from fastapi import APIRouter, BackgroundTasks, Depends, Form, HTTPException, Query, Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from sqlmodel import Session

import anyio
import json
import logging
import secrets
from urllib.parse import urlparse

from app import branding, runtime_config
from app.auth.confirm import password_problem
from app.auth.deps import require_role
from app.auth.session import delete_cookie, get_cookie, read_value, set_cookie, sign_value
from app.config import get_settings, is_weak_secret
from app.db import get_session
from app.i18n import LOCALES, get_current_locale
from app.i18n import gettext as _
from app.models import ApiKey, AppUser, Role
from app.services import (
    api_keys,
    audit,
    backup,
    mail_service,
    notification_templates,
    overseerr_service,
    plex_oauth,
    plex_service,
    settings_store,
    telegram_service,
    viewings,
)
from app.templating import SETTINGS_SECTIONS, templates

log = logging.getLogger("pum.settings")
router = APIRouter()

_PIN_COOKIE = "plex_setup_pin"
_PIN_SALT = "plex-setup-pin"

# The five tabs Settings had up to 1.8.13: old links open the closest section.
_OLD_GROUPS = {"notifiche": "email", "utenti": "promemoria", "sistema": "backup"}


def _valid_group(group: str) -> str:
    group = _OLD_GROUPS.get(group, group)
    return group if group in SETTINGS_SECTIONS else "plex"


def _context(session: Session, viewer: AppUser, group: str = "plex", **extra) -> dict:
    plex = runtime_config.plex_config()
    smtp = runtime_config.smtp_config()
    tg = runtime_config.telegram_config()
    ov = runtime_config.overseerr_config()
    seen = runtime_config.viewings_config()
    sched = runtime_config.reminder_schedule()
    sections = []
    if group == "plex" and plex["token"] and plex["server_name"]:
        sections = plex_service.list_sections_safe()
    ctx = {
        "current_user": viewer,
        "group": group,
        "plex_connected": bool(plex["token"]),
        "plex_email": plex["account_email"],
        "plex_server": plex["server_name"],
        "sections": sections,
        "default_sections": runtime_config.plex_default_sections(),
        "jobs": _jobs_status(session),
        "backups": backup.list_backups() if group == "backup" else [],
        "backup_keep": max(1, get_settings().backup_keep),
        "reminder_days_before": ",".join(str(d) for d in sched["before"]),
        "reminder_days_after": ",".join(str(-d) for d in sched["after"]),
        "digest_lookahead_days": runtime_config.digest_lookahead(),
        "notification_retention_days": runtime_config.notification_retention_days(),
        "currency_setting": runtime_config.currency()["setting"],
        "currencies": list(runtime_config.CURRENCIES),
        "local_login_visible": runtime_config.local_login_visible(),
        "api_enabled": runtime_config.api_enabled(),
        "api_keys": [
            {"key": k, "expired": api_keys.is_expired(k)} for k in api_keys.list_all(session)
        ] if group == "api" else [],
        "api_expiry_days": api_keys.EXPIRY_DAYS,
        "api_name_max": api_keys.NAME_MAX,
        "public_base_url": runtime_config.public_base_url(),
        "color_theme_setting": runtime_config.color_theme(),
        "color_themes": list(runtime_config.COLOR_THEMES),
        "smtp": smtp,
        "smtp_pass_set": bool(smtp["password"]),
        "smtp_sender_warning": mail_service.sender_warning(smtp),
        "telegram_username": tg["username"],
        "telegram_token_set": bool(tg["token"]),
        "overseerr_url": ov["url"],
        "overseerr_public_url": ov["public_url"],
        "overseerr_enabled": ov["enabled"],
        "overseerr_key_set": bool(ov["api_key"]),
        "overseerr_default_permissions": ov["default_permissions"],
        "telegram_bot_match": (
            overseerr_service.bot_match() if group == "richieste" and ov["enabled"] else {"checked": False}
        ),
        "viewings": {"chosen": seen["chosen"], "url": seen["url"], "key_set": bool(seen["api_key"])},
        "message": None,
        "error": None,
    }
    ctx.update(extra)
    # After the override, not before: a rejected save re-renders the form with
    # the values just typed, and the warning has to judge those rather than
    # keep reporting on what is still stored.
    ctx["smtp_sender_warning"] = mail_service.sender_warning(ctx["smtp"])
    return ctx


def _admin(viewer: AppUser = Depends(require_role(Role.superadmin))) -> AppUser:
    return viewer


def _jobs_status(session: Session) -> list[dict]:
    # Lazy import: the scheduler module is only relevant when it's running
    # (disabled in tests), same pattern as the /healthz check in main.py.
    from app import scheduler as sched_module

    return sched_module.jobs_status(session)


@router.get("/settings", response_class=HTMLResponse)
def settings_page(
    request: Request,
    group: str = Query("plex"),
    viewer: AppUser = Depends(_admin),
    session: Session = Depends(get_session),
):
    return templates.TemplateResponse(
        request, "settings.html", _context(session, viewer, group=_valid_group(group))
    )


# ---- SMTP ----

@router.post("/settings/smtp", response_class=HTMLResponse)
def save_smtp(
    request: Request,
    smtp_host: str = Form(""),
    smtp_port: str = Form(""),
    smtp_user: str = Form(""),
    smtp_pass: str = Form(""),
    smtp_from: str = Form(""),
    smtp_from_name: str = Form(""),
    smtp_reply_to: str = Form(""),
    smtp_tls: str = Form("false"),
    viewer: AppUser = Depends(_admin),
    session: Session = Depends(get_session),
):
    smtp_port = smtp_port.strip()
    smtp_reply_to = smtp_reply_to.strip()
    error = None
    if smtp_port and not (smtp_port.isdigit() and 1 <= int(smtp_port) <= 65535):
        error = _("SMTP port must be a number between 1 and 65535.")
    elif any("\r" in v or "\n" in v for v in
             (smtp_host, smtp_user, smtp_from, smtp_from_name, smtp_reply_to)):
        # Each of these ends up in a header, and EmailMessage refuses a header
        # holding a line break: saving one would fail every later send, with
        # nothing but a log line to show for it.
        error = _("Line breaks are not allowed in the SMTP fields.")
    elif smtp_reply_to and not mail_service.valid_address(smtp_reply_to):
        # A malformed Reply-To is worse than none: the header still ships and
        # every reply to a reminder bounces back at the user.
        error = _("Reply-To must be an email address.")
    if error:
        return templates.TemplateResponse(
            request,
            "settings.html",
            _context(
                session, viewer, group="email", error=error,
                # Keep what was just typed: _context() rebuilds `smtp` from the
                # STORED values, so without this a rejected save also wipes
                # every other field the admin had just filled in.
                smtp={
                    **runtime_config.smtp_config(),
                    "host": smtp_host,
                    "port": smtp_port,
                    "user": smtp_user,
                    "from_addr": smtp_from,
                    "from_name": smtp_from_name,
                    "reply_to": smtp_reply_to,
                    "tls": smtp_tls == "on",
                },
            ),
            status_code=400,
        )
    settings_store.set_value(session, "smtp_host", smtp_host)
    settings_store.set_value(session, "smtp_port", smtp_port)
    settings_store.set_value(session, "smtp_user", smtp_user)
    settings_store.set_value(session, "smtp_from", smtp_from)
    settings_store.set_value(session, "smtp_from_name", smtp_from_name)
    settings_store.set_value(session, "smtp_reply_to", smtp_reply_to)
    settings_store.set_value(session, "smtp_tls", "true" if smtp_tls == "on" else "false")
    if smtp_pass:  # blank keeps the existing password
        settings_store.set_value(session, "smtp_pass", smtp_pass)
    audit.record(session, viewer.id, "settings_smtp")
    return RedirectResponse("/settings?group=email", status_code=303)


@router.post("/settings/smtp/test", response_class=HTMLResponse)
def test_smtp(
    request: Request,
    to: str = Form(...),
    viewer: AppUser = Depends(_admin),
    session: Session = Depends(get_session),
):
    try:
        ok = mail_service.send_email(
            to, branding.branded(_("AccessFlow — test email")), _("SMTP is configured correctly.")
        )
        extra = (
            {"message": _("Test email sent to %s") % to}
            if ok
            else {"error": _("SMTP not configured (no host).")}
        )
    except Exception as exc:  # noqa: BLE001
        extra = {"error": _("Send failed: %s") % exc}
    return templates.TemplateResponse(
        request, "settings.html", _context(session, viewer, group="email", **extra)
    )


# ---- Telegram ----

@router.post("/settings/telegram", response_class=HTMLResponse)
def save_telegram(
    request: Request,
    telegram_bot_token: str = Form(""),
    telegram_bot_username: str = Form(""),
    viewer: AppUser = Depends(_admin),
    session: Session = Depends(get_session),
):
    settings_store.set_value(session, "telegram_bot_username", telegram_bot_username)
    if telegram_bot_token:  # blank keeps the existing token
        settings_store.set_value(session, "telegram_bot_token", telegram_bot_token)
        if get_settings().enable_bot:
            from app.bot.runner import restart_bot

            # Sync route runs in a worker thread; the bot lives on the event loop.
            anyio.from_thread.run(restart_bot, request.app)
    audit.record(session, viewer.id, "settings_telegram")
    return RedirectResponse("/settings?group=telegram", status_code=303)


@router.post("/settings/telegram/test", response_class=HTMLResponse)
def test_telegram(
    request: Request,
    viewer: AppUser = Depends(_admin),
    session: Session = Depends(get_session),
):
    try:
        me = telegram_service.get_me()
        msg = _("Bot OK: @%s") % me.get("username", "?")
        # If the SuperAdmin linked their Telegram, send a test message too.
        ok = True
        if viewer.telegram_id:
            ok = telegram_service.send_message(
                viewer.telegram_id, branding.branded(_("AccessFlow — test message."))
            )
            msg += " " + (_("(test message sent to your Telegram)") if ok else
                          _("(test message to your Telegram could not be sent)"))
        result = {"ok": ok, "text": msg}
    except Exception as exc:  # noqa: BLE001
        result = {"ok": False, "text": _("Bot test failed: %s") % exc}
    return templates.TemplateResponse(
        request, "settings.html",
        _context(session, viewer, group="telegram", telegram_test=result),
    )


# ---- Plex connect (OAuth PIN) ----

def _plex_down(request: Request, session: Session, viewer: AppUser, exc: Exception):
    log.warning("plex.tv sign-in failed: %s", type(exc).__name__)
    return templates.TemplateResponse(
        request, "settings.html",
        _context(session, viewer, error=_("Plex did not respond. Try again in a few minutes.")),
        status_code=503,
    )


@router.get("/settings/plex/connect")
def plex_connect(
    request: Request,
    viewer: AppUser = Depends(_admin),
    session: Session = Depends(get_session),
):
    try:
        pin = plex_oauth.create_pin()
    except Exception as exc:  # noqa: BLE001 - plex.tv down or unreachable
        return _plex_down(request, session, viewer, exc)
    forward = runtime_config.public_base_url() + "/settings/plex/callback"
    url = plex_oauth.build_auth_url(pin["code"], forward)
    response = RedirectResponse(url, status_code=303)
    set_cookie(response, _PIN_COOKIE, sign_value({"id": pin["id"]}, salt=_PIN_SALT), 600)
    return response


@router.get("/settings/plex/callback", response_class=HTMLResponse)
def plex_callback(
    request: Request,
    viewer: AppUser = Depends(_admin),
    session: Session = Depends(get_session),
):
    raw = get_cookie(request, _PIN_COOKIE)
    state = read_value(raw, salt=_PIN_SALT) if raw else None
    if not state:
        return RedirectResponse("/settings", status_code=303)

    try:
        token = plex_oauth.wait_for_pin(state["id"])
        email, servers = plex_oauth.list_servers(token) if token else (None, [])
    except Exception as exc:  # noqa: BLE001 - as above; plexapi has its own errors
        return _plex_down(request, session, viewer, exc)
    if not token:
        return templates.TemplateResponse(
            request,
            "settings.html",
            _context(session, viewer, error=_("Plex sign-in was not completed.")),
        )

    settings_store.set_value(session, "plex_token", token)
    settings_store.set_value(session, "plex_account_email", email or "")
    # The old server belongs to the previous login: kept, share/unshare hit its
    # machine id with the new token until a server was picked (or forever, if
    # the picker was left). Cleared, the next page forces the choice.
    for key in ("plex_server_id", "plex_server_name"):
        settings_store.delete_value(session, key)
    audit.record(session, viewer.id, "plex_connect", detail={"email": email})

    response = templates.TemplateResponse(
        request,
        "settings_plex_select.html",
        {"current_user": viewer, "servers": servers, "email": email},
    )
    delete_cookie(response, _PIN_COOKIE)
    return response


@router.post("/settings/plex/server")
def plex_select_server(
    server: str = Form(...),
    viewer: AppUser = Depends(_admin),
    session: Session = Depends(get_session),
):
    # server form value = "id|name"
    server_id, _sep, server_name = server.partition("|")
    settings_store.set_value(session, "plex_server_id", server_id)
    settings_store.set_value(session, "plex_server_name", server_name)
    audit.record(session, viewer.id, "plex_select_server", detail={"server": server_name})
    return RedirectResponse("/settings?group=plex", status_code=303)


@router.post("/settings/plex/disconnect")
def plex_disconnect(
    viewer: AppUser = Depends(_admin),
    session: Session = Depends(get_session),
):
    for key in ("plex_token", "plex_server_id", "plex_server_name", "plex_account_email"):
        settings_store.delete_value(session, key)
    audit.record(session, viewer.id, "plex_disconnect")
    return RedirectResponse("/settings?group=plex", status_code=303)


@router.post("/settings/plex/libraries")
def save_default_libraries(
    libraries: list[str] = Form(default=[]),
    viewer: AppUser = Depends(_admin),
    session: Session = Depends(get_session),
):
    settings_store.set_value(session, "plex_default_sections", json.dumps(libraries))
    audit.record(session, viewer.id, "set_default_libraries", detail={"count": len(libraries)})
    return RedirectResponse("/settings?group=plex", status_code=303)


# ---- Display currency ----

@router.post("/settings/currency")
def save_currency(
    currency: str = Form("EUR"),
    viewer: AppUser = Depends(_admin),
    session: Session = Depends(get_session),
):
    if currency not in runtime_config.CURRENCIES:
        currency = "EUR"
    settings_store.set_value(session, "currency", currency)
    audit.record(session, viewer.id, "settings_currency", detail={"currency": currency})
    return RedirectResponse("/settings?group=valuta", status_code=303)


# ---- Local login link visibility ----

@router.post("/settings/local-login")
def save_local_login_visible(
    local_login_visible: str = Form("false"),
    viewer: AppUser = Depends(_admin),
    session: Session = Depends(get_session),
):
    settings_store.set_value(
        session, "local_login_visible", "true" if local_login_visible == "on" else "false"
    )
    audit.record(session, viewer.id, "settings_local_login_visible")
    return RedirectResponse("/settings?group=accesso", status_code=303)


# ---- API ----

@router.post("/settings/api")
def save_api_enabled(
    api_enabled: str = Form("false"),
    viewer: AppUser = Depends(_admin),
    session: Session = Depends(get_session),
):
    enabled = api_enabled == "on"
    settings_store.set_value(session, "api_enabled", "true" if enabled else "false")
    audit.record(session, viewer.id, "settings_api", detail={"enabled": enabled})
    return RedirectResponse("/settings?group=api", status_code=303)


@router.post("/settings/api/keys", response_class=HTMLResponse)
def create_api_key(
    request: Request,
    name: str = Form(""),
    days: str = Form("0"),
    access: str = Form("ro"),
    current_password: str = Form(""),
    viewer: AppUser = Depends(_admin),
    session: Session = Depends(get_session),
):
    def page(status_code: int = 200, **extra):
        # The key is on this page and nowhere else: keep it out of any cache.
        return templates.TemplateResponse(
            request, "settings.html", _context(session, viewer, group="api", **extra),
            status_code=status_code, headers={"Cache-Control": "no-store"},
        )

    typed = {"api_form": {"name": name, "days": days, "access": access}}
    if access not in api_keys.ACCESS:
        return page(400, error=_("Choose what the key can do."), **typed)
    if days not in {"0", *map(str, api_keys.EXPIRY_DAYS)}:
        return page(400, error=_("Choose how long the key lasts."), **typed)
    # A key outlives the session: whoever finds this page open can't make one.
    if (problem := password_problem(request, viewer, current_password)) is not None:
        return page(problem[1], error=problem[0], **typed)
    try:
        key, secret = api_keys.create(session, viewer, name, int(days), access)
    except api_keys.KeyNameError:
        return page(400, error=_("Give the key a name no other key has."), **typed)
    return page(new_key={"name": key.name, "secret": secret})


@router.post("/settings/api/keys/{key_id}/revoke")
def revoke_api_key(
    key_id: int,
    viewer: AppUser = Depends(_admin),
    session: Session = Depends(get_session),
):
    key = session.get(ApiKey, key_id)
    if key is not None:  # already gone: same result
        api_keys.revoke(session, viewer, key)
    return RedirectResponse("/settings?group=api", status_code=303)


# ---- Color theme ----

@router.post("/settings/color-theme")
def save_color_theme(
    color_theme: str = Form(runtime_config.DEFAULT_COLOR_THEME),
    viewer: AppUser = Depends(_admin),
    session: Session = Depends(get_session),
):
    if color_theme not in runtime_config.COLOR_THEMES:
        color_theme = runtime_config.DEFAULT_COLOR_THEME
    settings_store.set_value(session, "color_theme", color_theme)
    audit.record(session, viewer.id, "settings_color_theme", detail={"theme": color_theme})
    return RedirectResponse("/settings?group=aspetto", status_code=303)


# ---- Reminder / dunning schedule ----

@router.post("/settings/reminders")
def save_reminders(
    reminder_days_before: str = Form(""),
    reminder_days_after: str = Form(""),
    viewer: AppUser = Depends(_admin),
    session: Session = Depends(get_session),
):
    before = runtime_config._parse_days(reminder_days_before, lo=1, hi=90)
    after = runtime_config._parse_days(reminder_days_after, lo=0, hi=90)
    # Empty parsed list -> store sentinel "none": an empty string would DELETE the
    # key in settings_store and silently revert to the ENV default.
    settings_store.set_value(
        session, "reminder_days_before",
        ",".join(map(str, before)) if before else "none",
    )
    settings_store.set_value(
        session, "reminder_days_after",
        ",".join(map(str, after)) if after else "none",
    )
    audit.record(
        session, viewer.id, "settings_reminders",
        detail={"before": before, "after": after},
    )
    return RedirectResponse("/settings?group=promemoria", status_code=303)


# ---- Background jobs (Settings > Jobs) ----

@router.post("/settings/jobs/{job_id}/interval")
def save_job_interval(
    job_id: str,
    interval_hours: str = Form(""),
    viewer: AppUser = Depends(_admin),
    session: Session = Depends(get_session),
):
    from app import scheduler as sched_module

    job = sched_module.job_by_id(job_id)
    if job is None or job["schedule"] != "interval":
        return RedirectResponse("/settings?group=jobs", status_code=303)
    try:
        n = runtime_config.clamp_job_interval_hours(int(interval_hours))
    except (ValueError, TypeError):
        n = runtime_config.DEFAULT_JOB_INTERVAL_HOURS
    settings_store.set_value(session, f"job_interval_hours:{job_id}", str(n))
    audit.record(
        session, viewer.id, "settings_job_interval", detail={"job": job_id, "hours": n}
    )
    sched_module.reschedule_job(job_id)
    return RedirectResponse("/settings?group=jobs", status_code=303)


@router.post("/settings/jobs/{job_id}/run-hour")
def save_job_run_hour(
    job_id: str,
    run_hour: str = Form(""),
    viewer: AppUser = Depends(_admin),
    session: Session = Depends(get_session),
):
    from app import scheduler as sched_module

    job = sched_module.job_by_id(job_id)
    if job is None or job["schedule"] != "daily":
        return RedirectResponse("/settings?group=jobs", status_code=303)
    try:
        n = runtime_config.clamp_job_run_hour(int(run_hour))
    except (ValueError, TypeError):
        n = get_settings().notify_hour
    settings_store.set_value(session, f"job_run_hour:{job_id}", str(n))
    audit.record(
        session, viewer.id, "settings_job_interval", detail={"job": job_id, "run_hour": n}
    )
    sched_module.reschedule_job(job_id)
    return RedirectResponse("/settings?group=jobs", status_code=303)


@router.post("/settings/jobs/{job_id}/run")
def run_job_now(
    job_id: str,
    background: BackgroundTasks,
    viewer: AppUser = Depends(_admin),
    session: Session = Depends(get_session),
):
    from app import scheduler as sched_module

    if job_id not in sched_module.JOB_IDS:
        return RedirectResponse("/settings?group=jobs", status_code=303)
    if job_id == "viewings" and viewings.enabled():  # minutes: a proxy would give up
        audit.record(session, viewer.id, "run_job_now", detail={"job": job_id})
        background.add_task(sched_module.run_job_now, job_id)
        return RedirectResponse("/appreciation?started=1", status_code=303)
    sched_module.run_job_now(job_id)
    audit.record(session, viewer.id, "run_job_now", detail={"job": job_id})
    return RedirectResponse("/settings?group=jobs", status_code=303)


# ---- Backups (Settings > Backup and restore) ----

@router.post("/settings/backups")
def backup_now(
    viewer: AppUser = Depends(_admin),
    session: Session = Depends(get_session),
):
    from app import scheduler as sched_module

    sched_module.run_job_now("db_backup")  # a failure shows on the card
    audit.record(session, viewer.id, "run_job_now", detail={"job": "db_backup"})
    return RedirectResponse("/settings?group=backup", status_code=303)


@router.get("/settings/backups/{name}")
def download_backup(
    name: str,
    viewer: AppUser = Depends(_admin),
    session: Session = Depends(get_session),
):
    path = backup.backup_path(name)
    if path is None:
        raise HTTPException(status_code=404)
    # The whole database leaves the server: always leave a trace of who took it.
    audit.record(session, viewer.id, "download_backup", detail={"file": name})
    return FileResponse(
        path, filename=name, media_type="application/octet-stream",
        headers={"Cache-Control": "no-store"},
    )


@router.post("/settings/digest")
def save_digest(
    digest_lookahead_days: str = Form(""),
    viewer: AppUser = Depends(_admin),
    session: Session = Depends(get_session),
):
    try:
        n = max(1, min(90, int(digest_lookahead_days)))
    except (ValueError, TypeError):
        n = get_settings().digest_lookahead_days
    settings_store.set_value(session, "digest_lookahead_days", str(n))
    audit.record(session, viewer.id, "settings_digest", detail={"lookahead_days": n})
    return RedirectResponse("/settings?group=promemoria", status_code=303)


@router.post("/settings/notification-retention")
def save_notification_retention(
    notification_retention_days: str = Form(""),
    viewer: AppUser = Depends(_admin),
    session: Session = Depends(get_session),
):
    # The clamp lives in runtime_config so the value we store and the value the
    # pruner reads can never drift apart. A blank/garbled field falls back to the
    # default rather than to 0 — "keep forever" has to be typed on purpose.
    try:
        n = int(notification_retention_days)
    except (ValueError, TypeError):
        n = runtime_config.DEFAULT_NOTIFICATION_RETENTION_DAYS
    n = runtime_config.clamp_retention_days(n)
    settings_store.set_value(session, "notification_retention_days", str(n))
    audit.record(
        session, viewer.id, "settings_notification_retention", detail={"days": n}
    )
    return RedirectResponse("/settings?group=storico", status_code=303)


# ---- Notification templates (per-channel, per-locale; admin-overridable) ----

def _templates_ctx(session: Session, viewer: AppUser, locale: str, **extra) -> dict:
    ctx = {
        "current_user": viewer,
        "group": "modelli",
        "entries": notification_templates.editor_entries(session, locale),
        "tpl_locale": locale,
        "common_vars": notification_templates.COMMON_VARS,
        "blocks": notification_templates.BLOCKS,
        "message": None,
        "error": None,
    }
    ctx.update(extra)
    return ctx


@router.get("/settings/templates", response_class=HTMLResponse)
def templates_page(
    request: Request,
    lang: str = "",
    viewer: AppUser = Depends(_admin),
    session: Session = Depends(get_session),
):
    return templates.TemplateResponse(
        request, "settings_templates.html",
        _templates_ctx(session, viewer, lang if lang in LOCALES else get_current_locale()),
    )


@router.post("/settings/templates/save", response_class=HTMLResponse)
def save_template(
    request: Request,
    tpl_type: str = Form(...),
    part: str = Form(...),
    locale: str = Form(...),
    text: str = Form(""),
    viewer: AppUser = Depends(_admin),
    session: Session = Depends(get_session),
):
    if (
        tpl_type not in notification_templates.TYPES
        or part not in notification_templates.PARTS
        or locale not in LOCALES
    ):
        return RedirectResponse("/settings/templates", status_code=303)
    err = notification_templates.validate(text, tpl_type, part)
    if err:
        return templates.TemplateResponse(
            request, "settings_templates.html",
            _templates_ctx(session, viewer, locale, error=_("Template error: %s") % err),
        )
    # Empty text deletes the override -> reverts to the built-in default.
    settings_store.set_value(session, f"ntpl:{tpl_type}:{part}:{locale}", text.strip())
    audit.record(
        session, viewer.id, "settings_template",
        detail={"type": tpl_type, "part": part, "locale": locale},
    )
    return templates.TemplateResponse(
        request, "settings_templates.html",
        _templates_ctx(session, viewer, locale, message=_("Template saved.")),
    )


@router.post("/settings/templates/reset")
def reset_template(
    tpl_type: str = Form(...),
    part: str = Form(...),
    locale: str = Form(...),
    viewer: AppUser = Depends(_admin),
    session: Session = Depends(get_session),
):
    settings_store.delete_value(session, f"ntpl:{tpl_type}:{part}:{locale}")
    audit.record(
        session, viewer.id, "settings_template",
        detail={"type": tpl_type, "part": part, "locale": locale, "reset": True},
    )
    return RedirectResponse(
        f"/settings/templates?lang={locale if locale in LOCALES else ''}", status_code=303)


# ---- Public base URL ----

def _clean_base_url(raw: str) -> str:
    """Normalize an admin-typed base URL, or "" if it isn't usable.
    A bare host gets https:// (the common paste); trailing slashes go, because
    every caller concatenates a path straight onto this."""
    url = raw.strip()
    if not url:
        return ""
    if "://" in url:
        scheme, _sep, rest = url.partition("://")
        if scheme.lower() not in ("http", "https") or not rest.strip("/"):
            return ""
    else:
        url = "https://" + url
    url = url.rstrip("/")
    # hostname, not netloc: "https://http:" has a netloc but nothing to reach.
    if not urlparse(url).hostname:
        return ""
    return url


@router.post("/settings/public-url")
def save_public_url(
    request: Request,
    public_base_url: str = Form(""),
    viewer: AppUser = Depends(_admin),
    session: Session = Depends(get_session),
):
    raw = public_base_url.strip()
    url = _clean_base_url(raw)
    if raw and not url:
        return templates.TemplateResponse(
            request,
            "settings.html",
            _context(
                session, viewer, group="indirizzo",
                error=_("That doesn't look like a valid URL: %s") % raw,
            ),
            status_code=400,
        )
    # An https URL turns on __Host- Secure cookies, which a browser on plain http
    # refuses: the admin would be signed out with no way back in to undo it.
    # The browser's own headers, not request.url.scheme (wrong behind a proxy
    # outside FORWARDED_ALLOW_IPS): Sec-Fetch-* only reaches secure origins.
    on_plain_http = request.headers.get("sec-fetch-site") is None and (
        request.headers.get("origin") or ""
    ).startswith("http://")
    if url.startswith("https://") and on_plain_http:
        return templates.TemplateResponse(
            request,
            "settings.html",
            _context(
                session, viewer, group="indirizzo",
                error=_("Open AccessFlow over https before saving an https address, "
                        "or you will be signed out and unable to sign back in."),
            ),
            status_code=400,
        )
    # Blank clears the override and falls back to the PUBLIC_BASE_URL env var.
    settings_store.set_value(session, "public_base_url", url)
    audit.record(session, viewer.id, "settings_public_url", detail={"url": url})
    return RedirectResponse("/settings?group=indirizzo", status_code=303)


# ---- Overseerr ----

@router.post("/settings/overseerr")
def save_overseerr(
    overseerr_url: str = Form(""),
    overseerr_public_url: str = Form(""),
    overseerr_api_key: str = Form(""),
    overseerr_default_permissions: str = Form("32"),
    overseerr_enabled: str = Form("false"),
    viewer: AppUser = Depends(_admin),
    session: Session = Depends(get_session),
):
    settings_store.set_value(session, "overseerr_url", overseerr_url.strip())
    settings_store.set_value(
        session, "overseerr_public_url", overseerr_public_url.strip()
    )
    settings_store.set_value(
        session, "overseerr_enabled", "true" if overseerr_enabled == "on" else "false"
    )
    if overseerr_default_permissions.isdigit():
        settings_store.set_value(
            session, "overseerr_default_permissions", overseerr_default_permissions
        )
    if overseerr_api_key:  # blank keeps existing key
        settings_store.set_value(session, "overseerr_api_key", overseerr_api_key)
    audit.record(session, viewer.id, "settings_overseerr")
    return RedirectResponse("/settings?group=richieste", status_code=303)


# ---- Viewings (Tautulli or Tracearr) ----

def _viewings_problem(source: str, url: str, key: str, changed: bool) -> str | None:
    if source not in viewings.NAMES:
        return _("Choose where to read the viewings from.")
    parts = urlparse(url)
    if parts.scheme not in ("http", "https") or not parts.hostname or parts.username or parts.query:
        return _("The address must start with http:// or https://.")
    if not key and changed:
        return _("Enter the API key too.")
    if not (key.isascii() and key.isprintable()) or " " in key:
        return _("This is not an API key: check what you pasted.")
    return None


def _viewings_test() -> dict:
    name = viewings.name()
    try:
        server = viewings.test()
    except viewings.ViewingsError as exc:
        texts = {
            "unreachable": _("%(name)s doesn't answer at this address."),
            "key": _("%(name)s answers, but rejects this key."),
            "answer": _("There is no %(name)s that can be used at this address (%(detail)s): check the address, "
                        "and that the program is up to date."),
            "other_server": _("%(name)s watches another Plex server, not the one connected here (%(detail)s).")
            if exc.detail else _("%(name)s doesn't watch any Plex server."),
        }
        return {"ok": False, "text": texts[exc.kind] % {"name": name, "detail": exc.detail}}
    return {"ok": True, "text": _("%(name)s answers. Plex server: %(server)s") % {"name": name, "server": server}}


@router.post("/settings/viewings", response_class=HTMLResponse)
def save_viewings(
    request: Request,
    source: str = Form(""),
    url: str = Form(""),
    api_key: str = Form(""),
    viewer: AppUser = Depends(_admin),
    session: Session = Depends(get_session),
):
    old = runtime_config.viewings_config()
    url, api_key = url.strip().rstrip("/"), api_key.strip()
    if not source:  # off: nothing left behind to be used by mistake
        for name in ("source", "url", "api_key"):
            settings_store.delete_value(session, f"viewings_{name}")
        audit.record(session, viewer.id, "settings_viewings", detail={"source": "off"})
        return RedirectResponse("/settings?group=visioni", status_code=303)
    # Another program or another address: the old key is not for them.
    changed = not old["api_key"] or (source, url) != (old["chosen"], old["url"])
    if problem := _viewings_problem(source, url, api_key, changed):
        return templates.TemplateResponse(
            request, "settings.html",
            _context(session, viewer, group="visioni", error=problem,
                     viewings={"chosen": source, "url": url, "key_set": False if changed else True}),
            status_code=400)
    settings_store.set_value(session, "viewings_source", source)
    settings_store.set_value(session, "viewings_url", url)
    if api_key:
        settings_store.set_value(session, "viewings_api_key", api_key)
    audit.record(session, viewer.id, "settings_viewings", detail={"source": source})
    return templates.TemplateResponse(
        request, "settings.html",
        _context(session, viewer, group="visioni", viewings_test=_viewings_test()))


# ---- Encryption key rotation ----

@router.post("/settings/rotate-key", response_class=HTMLResponse)
def rotate_key(
    request: Request,
    new_secret: str = Form(""),
    viewer: AppUser = Depends(_admin),
    session: Session = Depends(get_session),
):
    new_secret = new_secret.strip()
    if not new_secret:
        new_secret = secrets.token_urlsafe(48)  # auto-generate strong secret
    elif is_weak_secret(new_secret):
        # Same rule as startup: a shorter key rotates fine, then the app
        # refuses to boot once APP_SECRET_KEY is set to it.
        return templates.TemplateResponse(
            request,
            "settings.html",
            _context(
                session, viewer, group="chiave",
                error=_("New secret must be at least 32 characters."),
            ),
        )
    if new_secret == get_settings().app_secret_key:
        return templates.TemplateResponse(
            request,
            "settings.html",
            _context(
                session, viewer, group="chiave",
                error=_("New secret is identical to the current one."),
            ),
        )
    try:
        count = settings_store.rotate_secret(session, new_secret)
    except Exception as exc:  # noqa: BLE001 — abort cleanly, store untouched on raise
        return templates.TemplateResponse(
            request,
            "settings.html",
            _context(
                session, viewer, group="chiave",
                error=_("Key rotation failed: %s") % exc,
            ),
        )
    audit.record(session, viewer.id, "settings_rotate_key", detail={"rows": count})
    return templates.TemplateResponse(
        request,
        "settings_key_rotated.html",
        {"current_user": viewer, "new_secret": new_secret, "rows": count},
    )


@router.post("/settings/overseerr/test", response_class=HTMLResponse)
def test_overseerr(
    request: Request,
    viewer: AppUser = Depends(_admin),
    session: Session = Depends(get_session),
):
    try:
        status_info = overseerr_service.test()
        result = {
            "ok": True,
            "text": _("Connection OK and API key valid — Overseerr version %s")
            % status_info.get("version", "?"),
        }
    except overseerr_service.OverseerrUrlError as exc:
        result = {
            "ok": False,
            "text": _("URL unreachable — check the Base URL. (%s)") % exc,
        }
    except overseerr_service.OverseerrKeyError as exc:
        result = {
            "ok": False,
            "text": _("URL OK but the API key was rejected — check the API key. (%s)")
            % exc,
        }
    except Exception as exc:  # noqa: BLE001
        result = {"ok": False, "text": _("Overseerr test failed: %s") % exc}
    return templates.TemplateResponse(
        request, "settings.html",
        _context(session, viewer, group="richieste", overseerr_test=result),
    )

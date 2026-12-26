"""Append-only audit trail for sensitive actions."""
import json
from datetime import datetime, timedelta

from sqlalchemy import and_, or_
from sqlmodel import Session, select

from app.i18n import N_, get_current_locale, localize_iso
from app.i18n import gettext as _
from app.models import (
    AppUser,
    AuditLog,
    Invite,
    NotificationLog,
    NotificationType,
    Plan,
    Renewal,
    Subscription,
    local_date,
    utcnow,
)

# Human-readable templates (English source strings; translated at render time).
_ACTION_LABELS = {
    "login": N_("signed in"),
    "login_lockout": N_("login locked out (too many failed attempts)"),
    "send_reminder": N_("manually sent an expiry reminder"),
    "update_profile": N_("updated their profile"),
    "push_on": N_("turned on push notifications on a device"),
    "push_off": N_("turned off push notifications on a device"),
    "unsubscribe_email": N_("turned off email notifications from an email link"),
    "change_password": N_("changed their password"),
    "enable_mfa": N_("turned on two-step verification"),
    "disable_mfa": N_("turned off two-step verification"),
    "telegram_sync_overseerr": N_("synced Telegram ID with Overseerr"),
    "create_subscription": N_("assigned a plan"),
    "change_plan": N_("changed the plan"),
    "create_renewal": N_("created a renewal"),
    "extend_trial": N_("extended the trial"),
    "pay_renewal": N_("confirmed a payment / renewal"),
    "request_renewal": N_("requested a renewal"),
    "delete_renewal": N_("deleted a renewal request"),
    "suspend_access": N_("suspended access"),
    "reactivate_access": N_("reactivated access"),
    "remove_from_plex": N_("removed from Plex"),
    "wont_renew": N_("noted that they won't renew"),
    "wont_renew_undo": N_("noted that they may renew after all"),
    "set_libraries": N_("changed shared libraries"),
    "temp_libraries": N_("gave a library until a date"),
    "temp_libraries_end": N_("ended a temporary library"),
    "set_grace": N_("changed grace days"),
    "appreciation_out": N_("left out of the appreciation"),
    "appreciation_in": N_("counted again in the appreciation"),
    "assign_manager": N_("assigned a manager"),
    "change_role": N_("changed the role"),
    "delete_user": N_("deleted a user"),
    "create_invite": N_("created an invite"),
    "delete_invite": N_("withdrew an invite"),
    "resend_invite": N_("resent an invite email"),
    "extend_invite": N_("extended an invite"),
    "invite_expired": N_("invite expired"),
    "import_plex_users": N_("imported users from Plex"),
    "create_plan": N_("created a plan"),
    "edit_plan": N_("edited a plan"),
    "delete_plan": N_("deleted a plan"),
    "broadcast": N_("sent a broadcast"),
    "settings_smtp": N_("updated SMTP settings"),
    "settings_telegram": N_("updated Telegram settings"),
    "settings_overseerr": N_("updated Overseerr settings"),
    "settings_viewings": N_("updated the viewings settings"),
    "settings_public_url": N_("updated the public address"),
    "settings_reminders": N_("updated the reminder schedule"),
    "settings_digest": N_("updated the manager digest window"),
    "settings_job_interval": N_("changed a background job's run interval"),
    "run_job_now": N_("ran a background job manually"),
    "restore_backup": N_("restored a database backup"),
    "download_backup": N_("downloaded a database backup"),
    "settings_notification_retention": N_("updated the notification retention window"),
    "settings_brand": N_("changed the name or logo"),
    "settings_color_theme": N_("changed the color theme"),
    "settings_template": N_("edited a notification template"),
    "settings_rotate_key": N_("rotated the encryption key"),
    "rename_user": N_("renamed a user"),
    "add_note": N_("added a note"),
    "delete_note": N_("deleted a note"),
    "add_label": N_("added a label"),
    "remove_label": N_("removed a label"),
    "plex_connect": N_("connected Plex"),
    "plex_select_server": N_("selected the Plex server"),
    "plex_disconnect": N_("disconnected Plex"),
    "set_default_libraries": N_("set the default libraries"),
    "resync_libraries": N_("re-applied the shared libraries on Plex"),
    "stream_stopped": N_("stopped a stream"),
    "set_balance": N_("corrected the hours or credit left"),
    "set_rate": N_("changed the price per hour"),
    "gift": N_("gave time for free"),
    "set_expiry": N_("changed the expiry date"),
    "settings_currency": N_("changed the currency"),
    "settings_local_login_visible": N_("changed the visibility of the local sign-in"),
    "settings_api": N_("turned the API on or off"),
    "create_api_key": N_("created an API key"),
    "revoke_api_key": N_("revoked an API key"),
    "api_lockout": N_("too many attempts with a wrong API key"),
}


def record(
    session: Session,
    actor_id: int | None,
    action: str,
    target_type: str | None = None,
    target_id=None,
    detail: dict | None = None,
) -> None:
    if key := session.info.get("api_key"):  # set by app/api/deps.py
        detail = {**(detail or {}), "api_key": key}
    session.add(
        AuditLog(
            actor_id=actor_id,
            action=action,
            target_type=target_type,
            target_id=str(target_id) if target_id is not None else None,
            detail=json.dumps(detail) if detail else None,
        )
    )
    session.commit()


_STOP_REASONS = {
    "over": N_("hours, credit or subscription finished"),
    "limit": N_("more streams at the same time than the plan allows"),
}


def _amount(kind: str, value: int) -> str:
    """Seconds, or cents."""
    from app.services import meter, notification_templates

    locale = get_current_locale()
    if kind == "hours":
        return meter.hours_text(value, locale)
    return notification_templates._fmt_money(f"{value / 100:.2f}", locale)


def _change(detail: dict) -> str:
    kind = detail.get("kind", "credit")
    old, new = (
        _("of the plan") if detail.get(k) is None else _amount(kind, detail[k])
        for k in ("from", "to"))
    return f"{old} → {new}"


def _gift(detail: dict) -> str:
    parts = []
    if n := detail.get("days"):
        parts.append(_("1 day") if n == 1 else _("%(n)d days") % {"n": n})
    if n := detail.get("hours"):
        parts.append(_amount("hours", n * 3600))
    if n := detail.get("credit_cents"):
        parts.append(_amount("credit", n))
    return "+" + " + ".join(parts) if parts else ""


def _detail_summary(action: str, detail: dict | None) -> str:
    if not detail:
        return ""
    if action == "login":
        return detail.get("method", "")
    if action == "login_lockout":
        return f"{detail.get('username', '?')} @ {detail.get('ip', '?')}"
    if action == "send_reminder":
        return _("sent %(n)s message(s)") % {"n": detail.get("sent", 0)}
    if action == "update_profile":
        return ", ".join(detail.get("changed", []))
    if action in ("change_plan", "create_subscription"):
        return detail.get("plan", "")
    if action == "telegram_sync_overseerr":
        return detail.get("direction", "")
    if action == "extend_trial":
        days = _("+%(n)s days") % {"n": detail.get("days", "?")}
        return f"{days}, +{_amount('hours', detail['hours'] * 3600)}" if detail.get("hours") else days
    if action == "stream_stopped":
        return _(_STOP_REASONS.get(detail.get("reason"), ""))
    if action in ("set_balance", "set_rate"):
        return _change(detail)
    if action == "gift":
        return " · ".join(t for t in (_gift(detail), detail.get("reason", "")) if t)
    if action == "set_grace":
        return str(detail.get("grace_days", ""))
    if action == "change_role":
        return detail.get("role", "")
    if action in ("create_invite", "delete_invite", "resend_invite"):
        return detail.get("email", "")
    if action == "set_libraries":
        return ", ".join([f"+ {t}" for t in detail.get("given", [])]
                         + [f"− {t}" for t in detail.get("taken", [])])
    if action in ("temp_libraries", "temp_libraries_end"):
        titles = ", ".join(detail.get("titles", []))
        until = detail.get("until")
        return f"{titles} → {localize_iso(until, get_current_locale())}" if until else titles
    if action in ("add_label", "remove_label"):
        return detail.get("label", "")
    if action in ("create_plan", "edit_plan"):
        return detail.get("name") or detail.get("type") or ""
    if action == "broadcast":
        return str(detail.get("recipients", ""))
    if action == "settings_job_interval":
        if "run_hour" in detail:
            return _("%(job)s: daily at %(h)s:00") % {
                "job": detail.get("job", "?"), "h": detail.get("run_hour", "?")
            }
        return _("%(job)s: every %(h)sh") % {
            "job": detail.get("job", "?"), "h": detail.get("hours", "?")
        }
    if action == "settings_viewings":
        return _("Off") if detail.get("source") == "off" else detail.get("source", "").capitalize()
    if action == "settings_api":
        return _("On") if detail.get("enabled") else _("Off")
    if action in ("create_api_key", "revoke_api_key"):
        return detail.get("name", "")
    if action == "api_lockout":
        return detail.get("ip", "")
    if action == "run_job_now":
        return detail.get("job", "")
    if action == "import_plex_users":
        base = _("created %(c)s, skipped %(s)s") % {
            "c": detail.get("created", 0), "s": detail.get("skipped", 0)
        }
        if detail.get("activated"):
            base += ", " + _("activated %(a)s") % {"a": detail["activated"]}
        return base
    # Fallback: compact key=value list
    return ", ".join(f"{k}={localize_iso(v, get_current_locale())}" for k, v in detail.items())


def list_recent(
    session: Session,
    limit: int = 200,
    person_id: int | None = None,
    system: bool = False,
    action: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    before_id: int | None = None,
) -> list[dict]:
    """Enriched, human-readable audit entries (newest first).

    person_id -> what they did or what was done to them; system -> entries with no
    author. since (included) / until (excluded) are naive UTC, like created_at.
    before_id -> only entries older than that one (paging).
    """
    stmt = select(AuditLog)
    if person_id is not None:
        stmt = stmt.where(or_(AuditLog.actor_id == person_id,
                              _about_user(session, person_id)))
    if system:
        stmt = stmt.where(AuditLog.actor_id.is_(None))
    if action:
        stmt = stmt.where(AuditLog.action == action)
    if since is not None:
        stmt = stmt.where(AuditLog.created_at >= since)
    if until is not None:
        stmt = stmt.where(AuditLog.created_at < until)
    if before_id is not None:
        stmt = stmt.where(AuditLog.id < before_id)
    stmt = stmt.order_by(AuditLog.id.desc()).limit(limit)
    return _enrich_audit(session, session.exec(stmt).all())


def merge_repeats(entries: list[dict]) -> list[dict]:
    """The same action repeated with nothing in between, on the same day ->
    one entry (the newest) with every time in "times". Nothing is lost: only
    entries that would read exactly the same are put together."""
    same = ("actor_id", "action_key", "target_type", "target_id", "raw")
    out: list[dict] = []
    for e in entries:
        last = out[-1] if out else None
        if (last and all(last[k] == e[k] for k in same)
                and local_date(last["when"]) == local_date(e["when"])):
            last["times"].append(e["when"])
        else:
            out.append({**e, "times": [e["when"]]})
    return out


def by_day(rows: list[dict]) -> list[dict]:
    """[{day, label, rows}] in the order given, by day in the app's timezone.
    label: "Today" / "Yesterday" / None."""
    today = local_date(utcnow())
    labels = {today: _("Today"), today - timedelta(days=1): _("Yesterday")}
    days: list[dict] = []
    for r in rows:
        day = local_date(r["when"])
        if not days or days[-1]["day"] != day:
            days.append({"day": day, "label": labels.get(day), "rows": []})
        days[-1]["rows"].append(r)
    return days


def action_options(session: Session) -> list[tuple[str, str]]:
    """[(action, label)] for the actions that appear in the log, by label."""
    keys = session.exec(select(AuditLog.action).distinct()).all()
    return sorted(((k, _(_ACTION_LABELS.get(k, k))) for k in keys),
                  key=lambda kv: kv[1].lower())


def people_options(session: Session) -> list[tuple[int, str]]:
    """[(user_id, name)] for the person filter: everybody, by name."""
    rows = session.exec(select(AppUser.id, AppUser.real_name)).all()
    return sorted(((i, n) for i, n in rows), key=lambda kv: kv[1].lower())


def list_for_target(
    session: Session, target_type: str, target_id: int | str, limit: int = 5
) -> list[dict]:
    """Newest audit entries about one target (e.g. a user's detail page)."""
    stmt = (
        select(AuditLog)
        .where(AuditLog.target_type == target_type)
        .where(AuditLog.target_id == str(target_id))
        .order_by(AuditLog.id.desc())
        .limit(limit)
    )
    return _enrich_audit(session, session.exec(stmt).all())


def _about_user(session: Session, user_id: int):
    """Condition: entries about one user, i.e. the user row itself plus their
    subscriptions and renewals, which are logged under their own target types
    (reminders, renewals, payments, expiry overrides)."""
    sub_ids = list(session.exec(
        select(Subscription.id).where(Subscription.user_id == user_id)
    ).all())
    ren_ids = list(session.exec(
        select(Renewal.id).where(Renewal.subscription_id.in_(sub_ids))
    ).all()) if sub_ids else []
    cond = and_(
        AuditLog.target_type.in_(("app_user", "user")),  # "user": unsubscribe link
        AuditLog.target_id == str(user_id),
    )
    if sub_ids:
        cond = or_(cond, and_(AuditLog.target_type == "subscription",
                              AuditLog.target_id.in_([str(i) for i in sub_ids])))
    if ren_ids:
        cond = or_(cond, and_(AuditLog.target_type == "renewal",
                              AuditLog.target_id.in_([str(i) for i in ren_ids])))
    return cond


def list_for_user(
    session: Session, user_id: int, limit: int | None = None, actions=None
) -> list[dict]:
    """Newest audit entries about one user (see _about_user)."""
    stmt = select(AuditLog).where(_about_user(session, user_id))
    if actions is not None:
        stmt = stmt.where(AuditLog.action.in_(actions))
    stmt = stmt.order_by(AuditLog.id.desc())
    if limit is not None:
        stmt = stmt.limit(limit)
    return _enrich_audit(session, session.exec(stmt).all())


def _enrich_audit(session: Session, rows) -> list[dict]:
    # Resolve actor + (app_user) target names in one pass.
    ids: set[int] = set()
    for r in rows:
        if r.actor_id:
            ids.add(r.actor_id)
        if r.target_type == "app_user" and r.target_id and r.target_id.isdigit():
            ids.add(int(r.target_id))
    names: dict[int, str] = {}
    if ids:
        for u in session.exec(select(AppUser).where(AppUser.id.in_(ids))).all():
            names[u.id] = u.real_name

    out = []
    for r in rows:
        actor = names.get(r.actor_id) or (f"#{r.actor_id}" if r.actor_id else _("system"))
        target = None
        if r.target_type == "app_user" and r.target_id and r.target_id.isdigit():
            target = names.get(int(r.target_id))
        detail = json.loads(r.detail) if r.detail else None
        key = (detail or {}).get("api_key")
        summary = _detail_summary(r.action, {k: v for k, v in (detail or {}).items() if k != "api_key"})
        out.append({
            "id": r.id,
            "when": r.created_at,
            "actor_id": r.actor_id,
            "actor": actor,
            "action": _(_ACTION_LABELS.get(r.action, r.action)),
            "action_key": r.action,
            "target": target,
            "target_type": r.target_type,
            "target_id": r.target_id,
            "detail": " · ".join(t for t in (summary, key and f"API: {key}") if t),
            "summary": summary,
            "api_key": key,
            "raw": detail,
        })
    return out


# ---- Sent-notifications history (reads NotificationLog) ----

# English source strings; translated at render time. Legacy day-specific types map
# onto the same two human labels as the current generic ones.
_NTYPE_LABELS = {
    "expiry_reminder": N_("expiry reminder"),
    "overdue_reminder": N_("overdue notice"),
    "welcome": N_("welcome"),
    "manager_digest": N_("manager digest"),
    "manager_collect": N_("manager collect"),
    "trial_removal": N_("not renewed: remove from the server"),
    "renewal_request": N_("renewal request"),
    "renewal_paid": N_("payment confirmation"),
    "time_low": N_("hours or credit almost finished"),
    "time_over": N_("hours or credit finished"),
    "topup_paid": N_("hours or credit added"),
    "library_given": N_("temporary library given"),
    "library_end": N_("temporary library about to end"),
    "broadcast": N_("broadcast"),
    "invite": N_("invite"),
    "job_problem": N_("background job problem"),
    "expiry_7d": N_("expiry reminder"),
    "expiry_3d": N_("expiry reminder"),
    "expiry_1d": N_("expiry reminder"),
    "expiry_0d": N_("expiry reminder"),
    "overdue_1d": N_("overdue notice"),
    "overdue_3d": N_("overdue notice"),
}


# Types the app emits today — the type filter dropdown. Legacy day-specific
# members are intentionally omitted (they only exist in historical rows).
_FILTER_NTYPES = (
    NotificationType.expiry_reminder,
    NotificationType.overdue_reminder,
    NotificationType.welcome,
    NotificationType.manager_digest,
    NotificationType.trial_removal,
    NotificationType.renewal_request,
    NotificationType.renewal_paid,
    NotificationType.time_low,
    NotificationType.time_over,
    NotificationType.topup_paid,
    NotificationType.library_given,
    NotificationType.library_end,
    NotificationType.broadcast,
    NotificationType.invite,
    NotificationType.job_problem,
)


def notification_label(ntype: NotificationType) -> str:
    return _(_NTYPE_LABELS.get(ntype.value, ntype.value))


def notification_type_options() -> list[tuple[str, str]]:
    """[(value, label)] for the notification-type filter dropdown."""
    return [(t.value, _(_NTYPE_LABELS[t.value])) for t in _FILTER_NTYPES]


def _managed_ids(session: Session, manager_id: int) -> set[int]:
    """A manager's users + the manager themselves (digests are addressed to them)."""
    ids = set(
        session.exec(select(AppUser.id).where(AppUser.manager_id == manager_id)).all()
    )
    ids.add(manager_id)
    return ids


def notification_recipients(
    session: Session, for_manager_id: int | None = None
) -> dict[int, str]:
    """{user_id: real_name} for users who appear in the notification log — powers the
    recipient filter dropdown. Scoped to a manager's users (+ self) when set."""
    ids = {
        uid
        for uid in session.exec(select(NotificationLog.user_id).distinct()).all()
        if uid is not None  # invite emails predate the AppUser
    }
    if for_manager_id is not None:
        ids &= _managed_ids(session, for_manager_id)
    if not ids:
        return {}
    users = session.exec(select(AppUser).where(AppUser.id.in_(ids))).all()
    return dict(
        sorted(((u.id, u.real_name) for u in users), key=lambda kv: kv[1].lower())
    )


def _recipient_label(row, names: dict, invite_names: dict) -> str:
    if row.user_id is not None:
        return names.get(row.user_id) or f"#{row.user_id}"
    if row.invite_id is not None:
        return invite_names.get(row.invite_id) or _("invite no longer pending")
    return "—"


def list_notifications(
    session: Session,
    limit: int = 100,
    for_manager_id: int | None = None,
    user_id: int | None = None,
    ntype: NotificationType | None = None,
    status: str | None = None,
) -> list[dict]:
    """Enriched sent/failed notification rows (newest first).

    for_manager_id -> restrict to that manager's users (+ self); None = all.
    user_id / ntype / status -> optional filters. status in {"sent", "failed"}.
    """
    stmt = select(NotificationLog)
    if for_manager_id is not None:
        managed = _managed_ids(session, for_manager_id)
        stmt = stmt.where(NotificationLog.user_id.in_(managed))
    if user_id is not None:
        stmt = stmt.where(NotificationLog.user_id == user_id)
    if ntype is not None:
        stmt = stmt.where(NotificationLog.type == ntype)
    if status in ("sent", "failed"):
        stmt = stmt.where(NotificationLog.status == status)
    rows = session.exec(
        stmt.order_by(NotificationLog.id.desc()).limit(limit)
    ).all()
    return _enrich(session, rows)


def get_notification(
    session: Session, log_id: int, for_manager_id: int | None = None
) -> NotificationLog | None:
    """One log row, or None if missing or outside a manager's scope (same rule
    as list_notifications: their users + themselves; invite rows excluded)."""
    row = session.get(NotificationLog, log_id)
    if row is None:
        return None
    if for_manager_id is not None and row.user_id not in _managed_ids(
        session, for_manager_id
    ):
        return None
    return row


def describe_notification(session: Session, row: NotificationLog) -> dict:
    """The same enriched dict list_notifications builds, for a single row."""
    return _enrich(session, [row])[0]


def _enrich(session: Session, rows) -> list[dict]:
    # Resolve recipient names + plan names in one pass each.
    names: dict[int, str] = {}
    uids = {r.user_id for r in rows if r.user_id is not None}
    if uids:
        for u in session.exec(select(AppUser).where(AppUser.id.in_(uids))).all():
            names[u.id] = u.real_name
    # Invite emails have no AppUser: name them by the address invited. The invite
    # row is gone once withdrawn or accepted, hence the fallback.
    invite_names: dict[int, str] = {}
    inv_ids = {r.invite_id for r in rows if r.invite_id is not None}
    if inv_ids:
        for inv in session.exec(select(Invite).where(Invite.id.in_(inv_ids))).all():
            invite_names[inv.id] = inv.email
    plan_by_sub: dict[int, str | None] = {}
    sub_ids = {r.subscription_id for r in rows if r.subscription_id is not None}
    if sub_ids:
        subs = session.exec(
            select(Subscription).where(Subscription.id.in_(sub_ids))
        ).all()
        plan_names: dict[int, str] = {}
        plan_ids = {s.plan_id for s in subs}
        if plan_ids:
            for p in session.exec(select(Plan).where(Plan.id.in_(plan_ids))).all():
                plan_names[p.id] = p.name
        plan_by_sub = {s.id: plan_names.get(s.plan_id) for s in subs}

    out = []
    for r in rows:
        out.append({
            "id": r.id,
            "when": r.sent_at,
            "recipient": _recipient_label(r, names, invite_names),
            "type_label": _(_NTYPE_LABELS.get(r.type.value, r.type.value)),
            "type_key": r.type.value,
            "channel": r.channel.value,
            "plan": plan_by_sub.get(r.subscription_id),
            "status": r.status,
            "error": r.error,
        })
    return out

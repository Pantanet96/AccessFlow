"""One person's history: payments, access changes and messages in date order.

Nothing is stored for it: it reads the renewals, the activity log and the sent
notifications, so it covers what happened before this page existed. Messages go
back only as far as the notification retention (Settings).
"""
from sqlalchemy import func, or_
from sqlmodel import Session, select

from app.i18n import get_current_locale, localize_iso
from app.i18n import gettext as _
from app.models import (
    AppUser, Invite, InviteStatus, NotificationLog, Plan, Renewal, RenewalStatus,
    Subscription,
)
from app.services import audit

PAYMENT, ACCESS, MESSAGE = "payments", "access", "messages"

# Activity-log actions that belong here. Payments and reminders are read from
# their own tables, sign-ins and profile edits are not about the relationship.
_ACTIONS = {
    "create_subscription": (ACCESS, "sell"),
    "change_plan": (ACCESS, "sell"),
    "extend_trial": (ACCESS, "more_time"),
    "set_expiry": (ACCESS, "event"),
    "stream_stopped": (ACCESS, "stop_circle"),
    "set_balance": (ACCESS, "hourglass_top"),
    "set_rate": (ACCESS, "sell"),
    "gift": (ACCESS, "redeem"),
    "set_grace": (ACCESS, "event"),
    "appreciation_out": (ACCESS, "event"),
    "appreciation_in": (ACCESS, "event"),
    "suspend_access": (ACCESS, "block"),
    "reactivate_access": (ACCESS, "lock_open"),
    "remove_from_plex": (ACCESS, "person_remove"),
    "wont_renew": (ACCESS, "event_busy"),
    "wont_renew_undo": (ACCESS, "event_available"),
    "set_libraries": (ACCESS, "video_library"),
    "temp_libraries": (ACCESS, "more_time"),
    "temp_libraries_end": (ACCESS, "timer_off"),
    "assign_manager": (ACCESS, "supervisor_account"),
    "change_role": (ACCESS, "badge"),
    "delete_user": (ACCESS, "delete"),
    "push_on": (MESSAGE, "notifications_active"),
    "push_off": (MESSAGE, "notifications_off"),
    "unsubscribe_email": (MESSAGE, "notifications_off"),
}
_CHANNELS = {"email": "Email", "telegram": "Telegram", "push": "Push"}
_ICONS = {"email": "mail", "telegram": "send", "push": "notifications"}


def _entry(when, kind, icon, title, detail="", **extra) -> dict:
    return {"when": when, "kind": kind, "icon": icon, "title": title,
            "detail": detail, "actor": None, "amount": None, "preview": None,
            "failed": False, **extra}


def _renewals(session: Session, user: AppUser) -> list[Renewal]:
    return list(session.exec(
        select(Renewal).join(Subscription, Subscription.id == Renewal.subscription_id)
        .where(Subscription.user_id == user.id)
    ).all())


def _payments(renewals, plans, names) -> list[dict]:
    out = []
    for r in renewals:
        plan = plans[r.plan_id].name if r.plan_id in plans else ""
        bits = [f"{plan} ×{r.periods}" if (r.periods or 1) > 1 else plan]
        paid = r.status == RenewalStatus.paid
        if paid and r.collected_by in names:
            bits.append(_("collected by %(name)s") % {"name": names[r.collected_by]})
        if paid and r.causale:
            bits.append(_("Initial setup") if r.causale == "Initial setup" else r.causale)
        out.append(_entry(
            (r.paid_at or r.created_at) if paid else r.created_at, PAYMENT,
            "payments" if paid else "hourglass_top",
            _("Payment received") if paid else _("Renewal waiting for payment"),
            " · ".join(b for b in bits if b), amount=r.amount_cents,
        ))
    return out


def _detail(row: dict, plans_by_slug: dict, names: dict) -> str:
    raw, action = row["raw"] or {}, row["action_key"]
    if action in ("create_subscription", "change_plan"):
        plan = plans_by_slug.get(raw.get("plan"))
        return plan.name if plan else raw.get("plan", "")
    if action == "assign_manager":
        mid = raw.get("manager_id")
        return names.get(mid, "") if mid else _("No manager")
    if action == "set_expiry":
        return str(localize_iso(raw.get("expiry", ""), get_current_locale()))
    if action == "set_grace":
        return _("Grace: %(n)d days") % {"n": raw.get("grace_days", 0)}
    if action == "push_on":
        return raw.get("device", "")
    return row["summary"]


def _activity(session, user, plans, names) -> list[dict]:
    by_slug = {p.slug: p for p in plans.values()}
    out = []
    for row in audit.list_for_user(session, user.id, actions=list(_ACTIONS)):
        kind, icon = _ACTIONS[row["action_key"]]
        out.append(_entry(row["when"], kind, icon, row["action"],
                          _detail(row, by_slug, names),
                          actor=f"{row['actor']} (API: {row['api_key']})" if row["api_key"]
                          else row["actor"]))
    return out


def _messages(session, user, invite) -> list[dict]:
    mine = NotificationLog.user_id == user.id
    if invite is not None:
        mine = or_(mine, NotificationLog.invite_id == invite.id)
    rows = session.exec(select(NotificationLog).where(mine)).all()
    out = []
    for r in rows:
        channel, failed = r.channel.value, r.status == "failed"
        name = _CHANNELS.get(channel, channel)
        label = audit.notification_label(r.type)
        detail = (_("%(channel)s: not delivered") if failed
                  else _("%(channel)s: sent")) % {"channel": name}
        if failed and r.error:
            detail += f" · {_(r.error)}"
        out.append(_entry(
            r.sent_at, MESSAGE, _ICONS.get(channel, "mail"),
            label[:1].upper() + label[1:], detail, failed=failed,
            # Invite emails predate the user: a manager may not open them.
            preview=r.id if r.user_id is not None else None,
        ))
    return out


def _arrival(user: AppUser, invite: Invite | None, names: dict) -> list[dict]:
    if invite is None:
        return [_entry(user.created_at, ACCESS, "person_add", _("Added to the app"))]
    by = names.get(invite.created_by)
    return [
        _entry(user.created_at, ACCESS, "how_to_reg", _("Invite accepted")),
        _entry(invite.created_at, ACCESS, "outgoing_mail", _("Invited"),
               _("by %(name)s") % {"name": by} if by else ""),
    ]


def build(session: Session, user: AppUser) -> tuple[list[dict], dict]:
    """(entries newest first, summary)."""
    plans = {p.id: p for p in session.exec(select(Plan)).all()}
    names = dict(session.exec(select(AppUser.id, AppUser.real_name)).all())
    invite = session.exec(
        select(Invite)
        .where(func.lower(Invite.email) == user.plex_email.lower())
        .where(Invite.status == InviteStatus.accepted)
        .order_by(Invite.id.desc())
    ).first() if user.plex_email else None
    renewals = _renewals(session, user)
    messages = _messages(session, user, invite)

    entries = (_payments(renewals, plans, names) + _activity(session, user, plans, names)
               + messages + _arrival(user, invite, names))
    entries.sort(key=lambda e: e["when"], reverse=True)

    # A first payment at 0 (free period) is not money received.
    paid = [r for r in renewals if r.status == RenewalStatus.paid and r.amount_cents]
    starts = session.exec(
        select(Subscription.start_at).where(Subscription.user_id == user.id)).all()
    got = [m for m in messages if not m["failed"]]
    last = max(paid, key=lambda r: r.paid_at or r.created_at, default=None)
    return entries, {
        "since": min([user.created_at, *starts]),
        "paid_cents": sum(r.amount_cents for r in paid),
        "paid_count": len(paid),
        "last_payment": last and {"when": last.paid_at or last.created_at,
                                  "amount": last.amount_cents},
        "last_message": max(got, key=lambda m: m["when"], default=None),
    }

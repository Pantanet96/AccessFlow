"""SQLModel table definitions for AccessFlow."""
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

from pydantic import NaiveDatetime
from sqlalchemy import UniqueConstraint
from sqlmodel import Field, SQLModel

from app.models.enums import (
    InviteStatus,
    NotificationChannel,
    NotificationType,
    RenewalStatus,
    Role,
    SubscriptionStatus,
)


def utcnow() -> datetime:
    # Naive UTC: SQLite stores naive datetimes, so keeping everything naive
    # avoids aware/naive comparison errors when reading values back.
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _tz() -> ZoneInfo:
    from app.config import get_settings

    return ZoneInfo(get_settings().tz)


def to_local(dt: datetime) -> datetime:
    """Naive-UTC (or aware) datetime -> naive wall clock in the app's timezone."""
    aware = dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    return aware.astimezone(_tz()).replace(tzinfo=None)


def from_local(dt: datetime) -> datetime:
    """Naive wall clock in the app's timezone -> naive UTC (what the DB stores)."""
    return dt.replace(tzinfo=_tz()).astimezone(timezone.utc).replace(tzinfo=None)


def local_noon(day: date) -> datetime:
    """The naive-UTC instant to store for a day somebody typed.

    Noon, not midnight: local midnight is the day before in UTC, and adding
    months to that lands a day early at a month's end or across a clock change."""
    return from_local(datetime(day.year, day.month, day.day, 12))


def local_date(dt: datetime) -> date:
    """Calendar day of a naive-UTC datetime in the app's timezone (settings.tz).

    Day counts and weekdays that reach people (reminder steps, digest day) must
    follow the wall clock the scheduler runs on, not UTC: a scan at 00:30 Rome
    is still the previous day in UTC."""
    return to_local(dt).date()


class AppUser(SQLModel, table=True):
    __tablename__ = "app_user"

    id: int | None = Field(default=None, primary_key=True)
    role: Role = Field(index=True)
    real_name: str
    # Local-login username (SuperAdmin); Plex users may mirror plex_username.
    username: str | None = Field(default=None, unique=True, index=True)
    password_hash: str | None = None  # only set for local-login accounts

    plex_username: str | None = Field(default=None, index=True)
    plex_email: str | None = Field(default=None, index=True)
    plex_account_id: str | None = Field(default=None, unique=True, index=True)

    notify_email: str | None = None  # fallback -> plex_email
    telegram_id: str | None = Field(default=None, index=True)
    locale: str = Field(default="it")
    # Notification channel opt-in (a user may decline one of the two)
    notify_via_email: bool = Field(default=True)
    notify_via_telegram: bool = Field(default=True)
    # Manager-only: weekly "collect" digest. enabled + weekday (0=Mon..6=Sun).
    # Channels reuse notify_via_email / notify_via_telegram above.
    digest_enabled: bool = Field(default=True)
    digest_weekday: int = Field(default=0)

    manager_id: int | None = Field(default=None, foreign_key="app_user.id", index=True)
    is_active: bool = Field(default=True, index=True)
    # Bumped on logout / password change to invalidate all existing session
    # cookies server-side (the signed cookie carries the value it was issued at).
    session_gen: int = Field(default=0)

    # Access lifecycle / library sharing
    shared_libraries: str | None = None  # JSON list of section titles; null = global default
    access_suspended: bool = Field(default=False)  # libraries removed on Plex
    # Set by "Remove from Plex" (friend removed), cleared by "Reactivate access".
    # access_suspended alone can't tell a suspension from a removal.
    plex_removed_at: NaiveDatetime | None = None
    grace_days: int = Field(default=0)  # days after expiry before auto-suspend (0..15)
    overseerr_prev_permissions: int | None = None  # saved before disabling, restored on enable

    created_at: NaiveDatetime = Field(default_factory=utcnow)
    # Last broadcast.id this user has dismissed the in-app banner for; a newer
    # broadcast (matching their role, if targeted) shows again until dismissed.
    dismissed_broadcast_id: int | None = Field(default=None)
    # Onboarding modal shown once per account; replay from /profile sets
    # ?tutorial=1 instead of flipping this back to False.
    tutorial_seen: bool = Field(default=False)
    # Set at each local login from the typed password (the only moment it is
    # in clear): the stored hash can't be checked against the policy.
    password_weak: bool = Field(default=False)
    # From Tautulli or Tracearr (services/appreciation.py), once a day. checked
    # without last = known there, and never watched anything.
    last_viewed_at: NaiveDatetime | None = None
    viewings_checked_at: NaiveDatetime | None = None
    # An account used by a program, a relative who rarely watches: whoever would
    # only distort the score.
    out_of_appreciation: bool = Field(default=False)

    @property
    def effective_notify_email(self) -> str | None:
        return self.notify_email or self.plex_email

    @property
    def on_plex(self) -> bool:
        """As far as AccessFlow knows, a member of the server (even without libraries)."""
        return bool(self.plex_email) and self.plex_removed_at is None


class Plan(SQLModel, table=True):
    __tablename__ = "plan"

    id: int | None = Field(default=None, primary_key=True)
    name: str
    slug: str = Field(unique=True, index=True)
    # Duration template (None/None + is_unlimited for Family&Friends; Trial sets
    # duration per-subscription at apply time).
    duration_months: int | None = None
    duration_days: int | None = None
    is_unlimited: bool = False
    price_cents: int = 0
    is_paid: bool = False
    is_trial: bool = False
    active: bool = True
    libraries: str | None = None  # JSON list of section titles; null = global default
    # Name, duration and price in the messages about the end of a trial.
    offer_after_trial: bool = Field(default=False)
    # Pays for time watched, not for time passed: `hours` (paid plans and trials)
    # or `rate_cents` per hour, taken from a credit of `price_cents`. The duration
    # is then only how long they can be used. See services/meter.py.
    hours: int | None = None
    rate_cents: int | None = None
    # At the end of the hours or credit: also take the libraries away (else every
    # stream is stopped), and let them finish what they are watching.
    cut_sharing: bool = Field(default=False)
    let_finish: bool = Field(default=False)
    max_streams: int | None = None  # at the same time; null = no limit

    @property
    def metering(self) -> str | None:
        """"hours", "credit" or None (the usual plan, by date)."""
        return "hours" if self.hours else "credit" if self.rate_cents else None


class Subscription(SQLModel, table=True):
    __tablename__ = "subscription"

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="app_user.id", index=True)
    plan_id: int = Field(foreign_key="plan.id")
    start_at: NaiveDatetime = Field(default_factory=utcnow)
    expiry_at: NaiveDatetime | None = None  # None = unlimited
    status: SubscriptionStatus = Field(
        default=SubscriptionStatus.active, index=True
    )
    # They said so: no reminders, nothing to collect, no grace after the expiry.
    # Any new time (renewal, plan change, new date) clears it.
    wont_renew: bool = Field(default=False)
    # Hours and credit plans: what is left, in the units of services/meter.py
    # (null = nothing is counted), and how much there was after the last top-up.
    balance: int | None = None
    balance_full: int | None = None
    balance_step: int = Field(default=0)  # last notice given: meter.LOW, NEAR, OVER
    rate_cents: int | None = None  # their own price per hour, instead of the plan's
    finishing: str | None = None  # JSON: what they were watching when it ended
    created_at: NaiveDatetime = Field(default_factory=utcnow)


class Renewal(SQLModel, table=True):
    __tablename__ = "renewal"

    id: int | None = Field(default=None, primary_key=True)
    subscription_id: int = Field(foreign_key="subscription.id", index=True)
    plan_id: int = Field(foreign_key="plan.id")  # price snapshot
    periods: int = Field(default=1)  # how many plan durations this renewal buys
    amount_cents: int = 0
    status: RenewalStatus = Field(default=RenewalStatus.pending, index=True)
    causale: str | None = None  # transaction text, set when marked paid
    due_at: NaiveDatetime | None = None
    paid_at: NaiveDatetime | None = Field(default=None, index=True)
    created_by: int | None = Field(default=None, foreign_key="app_user.id")
    collected_by: int | None = Field(default=None, foreign_key="app_user.id")
    created_at: NaiveDatetime = Field(default_factory=utcnow)


class NotificationLog(SQLModel, table=True):
    __tablename__ = "notification_log"

    id: int | None = Field(default=None, primary_key=True)
    # Null for invite emails: the invitee has no AppUser until they first sign
    # in with Plex. Exactly one of user_id / invite_id is set.
    user_id: int | None = Field(default=None, foreign_key="app_user.id", index=True)
    # Plain column, not a FK: withdrawing an invite deletes the invite row and
    # the send history must survive that (see migration bab6915f4e8c).
    invite_id: int | None = Field(default=None, index=True)
    # Broadcast rows only: which Broadcast text they pushed (plain column, so
    # the content preview can regenerate it without storing message bodies).
    broadcast_id: int | None = Field(default=None, index=True)
    subscription_id: int | None = Field(
        default=None, foreign_key="subscription.id"
    )
    type: NotificationType
    channel: NotificationChannel
    # Successful sends use the real dedup key; failed attempts use "fail:<uuid>"
    # so they never collide and never block the real send's retry next run.
    dedup_key: str = Field(unique=True, index=True)
    status: str = Field(default="sent", index=True)  # "sent" | "failed"
    error: str | None = None  # human-readable reason when status == "failed"
    sent_at: NaiveDatetime = Field(default_factory=utcnow)


class Broadcast(SQLModel, table=True):
    """Persisted broadcast text backing the in-app banner (dismissed per-user
    via AppUser.dismissed_broadcast_id). Independent of the Telegram/email push
    in NotificationLog, which is fire-and-forget."""
    __tablename__ = "broadcast"

    id: int | None = Field(default=None, primary_key=True)
    message: str
    # Email subject and push title. Null = the word for "announcement" in each
    # recipient's language.
    subject: str | None = None
    only_role: Role | None = Field(default=None)
    # Set when the audience was narrowed by more than one role: ",3,17,", the
    # users picked at send time. The banner is for them only. Null = only_role.
    recipient_ids: str | None = None
    # One per confirmation page: sending the same page twice sends once.
    token: str | None = Field(default=None, unique=True, index=True)
    created_at: NaiveDatetime = Field(default_factory=utcnow)


class Invite(SQLModel, table=True):
    __tablename__ = "invite"

    id: int | None = Field(default=None, primary_key=True)
    email: str = Field(index=True)
    real_name: str
    intended_role: Role = Field(default=Role.user)
    manager_id: int | None = Field(default=None, foreign_key="app_user.id")
    plan_id: int | None = Field(default=None, foreign_key="plan.id")
    trial_days: int | None = None
    libraries: str | None = None  # JSON list of section titles; null = global default
    token: str = Field(unique=True, index=True)
    status: InviteStatus = Field(default=InviteStatus.pending, index=True)
    plex_invite_sent_at: NaiveDatetime | None = None
    expires_at: NaiveDatetime | None = None  # pending past this -> expired by the daily scan
    created_by: int | None = Field(default=None, foreign_key="app_user.id")
    created_at: NaiveDatetime = Field(default_factory=utcnow)


class AppSetting(SQLModel, table=True):
    __tablename__ = "app_setting"

    key: str = Field(primary_key=True)
    value: str  # Fernet-encrypted


class PushDevice(SQLModel, table=True):
    """A browser that agreed to receive push notifications for a user."""
    __tablename__ = "push_device"

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="app_user.id", index=True)
    # Address the push service gave this browser. Whoever has it (and the VAPID
    # key) can send here: never show it or write it to a log.
    endpoint: str = Field(unique=True, index=True)
    p256dh: str  # browser's public key, base64url
    auth: str    # shared secret, base64url
    key_id: str  # fingerprint of the VAPID key it subscribed with
    label: str = ""  # "Chrome · Android"
    # Password/MFA change: nothing is sent until the owner opens the app there
    # again. Removing it from the profile deletes it.
    paused: bool = Field(default=False)
    # The push service dropped this endpoint for good. Same wait, but the browser
    # has to subscribe anew.
    gone: bool = Field(default=False)
    created_at: NaiveDatetime = Field(default_factory=utcnow)


class UserNote(SQLModel, table=True):
    """Free text about a user, for whoever manages them. The user never sees it."""
    __tablename__ = "user_note"

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="app_user.id", index=True)
    author_id: int | None = Field(default=None, foreign_key="app_user.id")
    text: str
    created_at: NaiveDatetime = Field(default_factory=utcnow)


class Label(SQLModel, table=True):
    """A word to group users by ("gym"). Gone with the last user who has it."""
    __tablename__ = "label"

    id: int | None = Field(default=None, primary_key=True)
    name: str = Field(unique=True, index=True)


class UserLabel(SQLModel, table=True):
    __tablename__ = "user_label"

    user_id: int = Field(foreign_key="app_user.id", primary_key=True)
    label_id: int = Field(foreign_key="label.id", primary_key=True, index=True)


class TempLibrary(SQLModel, table=True):
    """A library on top of the normal ones, up to a day (included, local time).
    The normal list is never touched, so the end needs nothing put back."""
    __tablename__ = "temp_library"
    __table_args__ = (UniqueConstraint("user_id", "title"),)

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="app_user.id", index=True)
    title: str
    until: date


class ApiKey(SQLModel, table=True):
    """A key for /api/v1. Revoking one deletes the row: the activity log keeps
    the trace. Only the hash is stored, so a lost key can't be shown again."""
    __tablename__ = "api_key"

    id: int | None = Field(default=None, primary_key=True)
    name: str = Field(unique=True)
    scope: str = Field(default="ro")  # "ro" | "rw"
    # "rw" only: may also do what can't be undone (app/api/write.py).
    allow_danger: bool = Field(default=False)
    prefix: str  # first characters of the key, to tell which one it is
    key_hash: str = Field(unique=True, index=True)  # sha256: the key is random, not a password
    # The key works as long as this account is an active superadmin.
    created_by: int = Field(foreign_key="app_user.id")
    created_at: NaiveDatetime = Field(default_factory=utcnow)
    expires_at: NaiveDatetime | None = None  # None = no expiry
    last_used_at: NaiveDatetime | None = None
    last_used_ip: str | None = None


class ApiRequest(SQLModel, table=True):
    """A write sent with an Idempotency-Key: asked again, it answers the same
    without doing anything. status None = running, or interrupted halfway."""
    __tablename__ = "api_request"

    id: int | None = Field(default=None, primary_key=True)
    # One space for all the API keys: a retry after changing key is still a retry.
    idempotency_key: str = Field(unique=True, index=True)
    fingerprint: str  # sha256 of method, address and body
    status: int | None = None
    response: str | None = None  # JSON
    created_at: NaiveDatetime = Field(default_factory=utcnow, index=True)


class Appreciation(SQLModel, table=True):
    """How much the contents were appreciated, 0-100, as calculated on a day over
    the 90 before it: one row for each library and one for all of them. No row
    says who watched what: that stays in Tautulli or Tracearr."""
    __tablename__ = "appreciation"
    __table_args__ = (UniqueConstraint("day", "library"),)

    id: int | None = Field(default=None, primary_key=True)
    day: date
    library: str = ""  # key of the Plex section; "" = all of them
    title: str = ""
    score: int | None = None  # None = too few people to tell
    # The four parts, 0-100. None = nothing to calculate it on.
    watch: int | None = None
    back: int | None = None
    goon: int | None = None
    fresh: int | None = None
    people: int = 0  # with access
    watchers: int = 0
    plays: int = 0
    new_titles: int = 0


class AuditLog(SQLModel, table=True):
    __tablename__ = "audit_log"

    id: int | None = Field(default=None, primary_key=True)
    actor_id: int | None = Field(default=None, foreign_key="app_user.id")
    action: str = Field(index=True)
    target_type: str | None = None
    target_id: str | None = None
    detail: str | None = None  # JSON-encoded
    created_at: NaiveDatetime = Field(default_factory=utcnow)

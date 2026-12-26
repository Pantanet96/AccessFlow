"""Enums shared across tables. Each member's name == value (stored as that string)."""
import enum


class Role(str, enum.Enum):
    superadmin = "superadmin"
    admin = "admin"
    moderator = "moderator"
    user = "user"


class SubscriptionStatus(str, enum.Enum):
    active = "active"
    expired = "expired"
    cancelled = "cancelled"


class RenewalStatus(str, enum.Enum):
    pending = "pending"
    paid = "paid"


class NotificationType(str, enum.Enum):
    expiry_reminder = "expiry_reminder"    # any pre-expiry / day-0 reminder
    overdue_reminder = "overdue_reminder"  # any post-expiry dunning notice
    # Legacy day-specific members kept so historical notification_log rows still
    # deserialize (name==value, TEXT column, no DB enum constraint).
    expiry_7d = "expiry_7d"
    expiry_3d = "expiry_3d"
    expiry_1d = "expiry_1d"
    expiry_0d = "expiry_0d"
    overdue_1d = "overdue_1d"
    overdue_3d = "overdue_3d"
    manager_collect = "manager_collect"
    manager_digest = "manager_digest"  # weekly cumulative collect digest
    trial_removal = "trial_removal"    # staff: lapsed trial still on the server
    renewal_request = "renewal_request"  # manager: a user asked to renew
    renewal_paid = "renewal_paid"      # user: payment recorded, new expiry
    library_given = "library_given"    # user: temporary libraries just given
    library_end = "library_end"        # user: temporary libraries about to end
    time_low = "time_low"              # user: hours or credit almost finished
    time_over = "time_over"            # user: hours or credit finished
    gift = "gift"                      # user: days, hours or credit for free
    topup_paid = "topup_paid"          # user: hours or credit added
    invite = "invite"                  # invite email (no AppUser yet)
    broadcast = "broadcast"
    welcome = "welcome"
    job_problem = "job_problem"        # superadmin: a background job went wrong (push only)


class NotificationChannel(str, enum.Enum):
    email = "email"
    telegram = "telegram"
    push = "push"  # browser notification, per device (PushDevice)


class InviteStatus(str, enum.Enum):
    pending = "pending"
    accepted = "accepted"
    expired = "expired"

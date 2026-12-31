"""What the API returns. Every field is chosen here: a column added to a table
never comes out by itself (password hashes, invite links, tokens stay in)."""
from datetime import date, datetime, timezone
from typing import Annotated, Any, Generic, Literal, TypeVar

from pydantic import AfterValidator, BaseModel, Field

T = TypeVar("T")

# The database holds naive UTC: say so, or clients read it as their own time.
Moment = Annotated[
    datetime,
    AfterValidator(lambda d: (d if d.tzinfo else d.replace(tzinfo=timezone.utc))
                   .astimezone(timezone.utc)),
]


class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int = Field(description="How many there are in all, not only in this page")
    limit: int
    offset: int


class MoneyPage(Page[T], Generic[T]):
    currency: str | None = Field(description="ISO code, null if none is set")
    total_cents: int = Field(description="Sum over all pages")


class Listing(BaseModel, Generic[T]):
    items: list[T]


class Ref(BaseModel):
    id: int
    name: str


class Me(BaseModel):
    app: str
    version: str
    key: str = Field(description="Name of the key in use")
    scope: str = Field(description="ro = read only, rw = read and write")
    allow_danger: bool = Field(description="May also do what can't be undone")
    expires_at: Moment | None
    timezone: str
    today: date
    currency: str | None


class Overview(BaseModel):
    today: date
    people: dict[str, int] = Field(description="How many in each state, see /users")
    to_collect: int = Field(description="Paid plans expiring within 7 days or overdue")
    to_collect_cents: int
    hours_or_credit_finished: int = Field(description="People who used up the hours or credit of their plan")
    pending_renewals: int = Field(description="Renewals waiting for their payment")
    pending_renewals_cents: int
    to_remove: int = Field(description="Subscription over, still members of the Plex server, usually with no library any more: see /removals")
    paid_but_suspended: int = Field(description="Subscription valid but access is off")
    without_subscription: int
    pending_invites: int
    jobs_with_problems: list[str]
    collected_this_month_cents: int
    currency: str | None


Channel = Literal["email", "telegram", "push"]


class User(BaseModel):
    id: int
    name: str
    role: str = Field(description="superadmin, admin, moderator or user")
    state: str = Field(description=(
        "active; soon = expires within 7 days; expired; suspended = access off; "
        "off = removed from AccessFlow; none = no subscription; "
        "staff = no subscription and not a plain user"))
    email: str | None = Field(description="Address of the Plex account")
    plex_username: str | None
    notify_email: str | None = Field(description="Where the messages go")
    manager: Ref | None = Field(description="null = the superadmin's own")
    labels: list[str]
    plan: Ref | None
    # No time next to it: access lasts the whole day, and the stored instant, in
    # UTC, can fall on the day before.
    expires_on: date | None = Field(description=(
        "Last day of the subscription, included; null = never, or no plan. "
        "Access goes on for grace_days more, unless wont_renew"))
    days_left: int | None = Field(description="Negative once expired")
    minutes_left: int | None = Field(description=(
        "Of viewing, on a plan by the hour or on credit (then at their price per hour); null = any other plan"))
    credit_left_cents: int | None = Field(description="null = not a credit plan")
    wont_renew: bool
    access_suspended: bool = Field(description="true = no library any more, but maybe still a member of the server")
    grace_days: int = Field(description="Days of access after the expiry")
    removed_from_plex_at: Moment | None = Field(description="null = never taken off the Plex server from here")
    created_at: Moment
    last_viewed_at: Moment | None = Field(description=(
        "Last time they watched something, read once a day; null = never, or not known (see viewings_known)"))
    out_of_appreciation: bool = Field(description=(
        "Left out by choice of the appreciation and of idle_days"))
    viewings_known: bool = Field(description=(
        "false = nothing is known about what they watch: no Tautulli or Tracearr connected, or they are not in it"))


class TempLibrary(BaseModel):
    id: int
    title: str
    until: date = Field(description="Last day, included")


class Note(BaseModel):
    id: int
    text: str
    author: str | None
    created_at: Moment


class Renewal(BaseModel):
    id: int
    status: str = Field(description="pending or paid")
    plan: str | None
    periods: int
    amount_cents: int
    reference: str | None = Field(description="Text written when it was paid")
    due_on: date | None
    paid_at: Moment | None
    created_at: Moment


class UserDetail(User):
    subscription_id: int | None
    price_per_hour_cents: int | None = Field(description="On credit: theirs, or the plan's; null = any other plan")
    all_libraries: bool = Field(description="Every library is shared, `libraries` is empty")
    libraries: list[str]
    temporary_libraries: list[TempLibrary]
    notes: list[Note]
    reachable_by: list[Channel] = Field(
        description="Where this person can get messages (receipts, reminders) now; empty = nothing reaches them")
    renewals: list[Renewal]
    currency: str | None


class ToCollect(BaseModel):
    user_id: int
    name: str
    subscription_id: int
    plan: str
    expires_on: date
    days_left: int
    amount_cents: int


class PendingRenewal(BaseModel):
    id: int
    user_id: int
    name: str
    subscription_id: int
    plan: str | None
    periods: int
    amount_cents: int
    expires_on: date | None
    days_left: int | None
    created_at: Moment


class ToRemove(BaseModel):
    user_id: int
    name: str
    plan: str
    expired_on: date
    days_over: int
    wont_renew: bool
    access_suspended: bool = Field(description="true = no library any more, only still a member of the server")


class Plan(BaseModel):
    id: int
    name: str
    active: bool = Field(description="false = no longer offered")
    kind: str = Field(description="paid, free or trial")
    duration_months: int | None = Field(description="With hours or credit: the time to use them in")
    duration_days: int | None
    hours: int | None = Field(description="Hours of viewing it gives; null = not by the hour")
    price_per_hour_cents: int | None = Field(description=(
        "Credit plans: price_cents is the credit of a top-up, used up at this price"))
    when_over: str | None = Field(description=(
        "Hours or credit finished: stop = every stream is stopped, cut = the libraries go too; null = by date"))
    let_finish: bool = Field(description="What they are watching when it finishes goes on to its end")
    max_streams: int | None = Field(description="At the same time; null = no limit")
    unlimited: bool
    price_cents: int
    libraries: list[str] | None = Field(description="null = the default libraries")


class Plans(Listing[Plan]):
    currency: str | None


class Library(BaseModel):
    title: str


class Score(BaseModel):
    score: int | None = Field(description=(
        "0-100 over the last 90 days: do people watch, come back, go on with what they start, "
        "find the new titles. null = fewer than 5 people watched something"))
    change: int | None = Field(description=(
        "Points since three months earlier; less than 10 is chance. null = nothing to compare with"))
    people: int = Field(description="With access")
    watchers: int = Field(description="How many of them watched something in the 90 days")
    come_back: int | None = Field(description="% of the weeks in which each of them watched something, on average")
    go_on: int | None = Field(description="% of what they started that they went on with")
    new_titles_watched: int | None = Field(description=(
        "% of the titles added one to four months ago that somebody watched; null = fewer than 5 were added"))


class LibraryScore(Score):
    title: str


class ScoreDay(BaseModel):
    day: date
    score: int | None


class Appreciation(BaseModel):
    source: str | None = Field(description="Tautulli or Tracearr; null = none connected in Settings, and then no result")
    day: date | None = Field(default=None, description="When it was calculated; null = not yet")
    total: Score | None = None
    libraries: list[LibraryScore] = []
    history: list[ScoreDay] = Field(default=[], description="The total over time, oldest first, one year at most")


class Invite(BaseModel):
    id: int
    email: str
    name: str
    role: str
    manager: Ref | None
    plan: Ref | None
    created_at: Moment
    expires_at: Moment | None
    days_left: int | None


class ManagerMonth(BaseModel):
    manager: Ref | None = Field(description="null = the superadmin's own")
    collected_cents: int
    still_to_collect_cents: int
    paying_users: int


class PlanCount(BaseModel):
    name: str
    active_subscriptions: int


class ReportSummary(BaseModel):
    month: str
    currency: str | None
    collected_cents: int
    still_to_collect_cents: int = Field(description="Plans expiring in the month, not paid yet")
    previous_month_cents: int
    next_month_expected_cents: int
    renewal_rate: float | None = Field(description="Percent; null when nothing was due")
    paying_users: int
    average_per_user_cents: int
    managers: list[ManagerMonth]
    plans: list[PlanCount]


class MonthTotal(BaseModel):
    month: str
    collected_cents: int


class MonthTotals(Listing[MonthTotal]):
    currency: str | None


class Payment(BaseModel):
    paid_at: Moment
    paid_on: date
    user_id: int | None
    name: str
    plan: str
    amount_cents: int
    reference: str
    collected_by: str | None
    manager: str | None


class AuditEntry(BaseModel):
    id: int
    at: Moment
    actor_id: int | None
    actor: str | None = Field(description="null = AccessFlow by itself")
    action: str
    target_type: str | None
    target_id: str | None
    target: str | None = Field(description="Name, when the target is a person")
    detail: dict[str, Any] | None


class AuditPage(Listing[AuditEntry]):
    next_before_id: int | None = Field(
        description="Pass it as before_id for the next page; null at the end")


class JobProblem(BaseModel):
    kind: str
    count: int
    details: list[str]


class JobRun(BaseModel):
    at: Moment
    status: str = Field(description="ok, partial, failed or skipped")
    problems: list[JobProblem]


class Job(BaseModel):
    id: str
    next_run_at: Moment | None
    last_run: JobRun | None


# ---- Answers to a write ----

class PaymentDone(BaseModel):
    renewal_id: int
    amount_cents: int
    periods: int
    access_restored: bool = Field(description=(
        "false = recorded, but Plex did not respond and they are still suspended: reactivate later"))
    user: UserDetail


class Sent(BaseModel):
    sent: int = Field(description="Messages sent; 0 = no channel reaches this person")


class InviteDone(BaseModel):
    id: int
    email: str
    name: str
    expires_at: Moment | None
    email_sent: bool = Field(description="Whether this request sent the email")


class Withdrawn(BaseModel):
    withdrawn_on_plex: bool = Field(description=(
        "false = withdrawn here, but Plex did not confirm: check on plex.tv"))


class Reached(Ref):
    reachable_by: list[Channel] = Field(description="Empty = they only see it on the site")


class BroadcastDone(BaseModel):
    dry_run: bool
    recipients: int
    unreachable: int = Field(description="Recipients that no message reaches: they only see it on the site")
    people: list[Reached]
    sent: int = Field(0, description="Messages sent: one person may get it on more channels")
    failed: int = 0

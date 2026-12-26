"""Write endpoints: the buttons of the site, one address each. What they do is in
services/actions.py; here are the checks a page makes by not showing a button.

Never here: roles, passwords, settings, backups, keys.
"""
from datetime import date
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, Path, Query
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, func, select

from app.api import schemas as s
from app.api.errors import ApiError, not_found
from app.api.once import Writer, dangerous, once, writer
from app.api.read import _ID, STATES, user_detail, ways
from app.models import (
    AppUser, Invite, InviteStatus, Plan, Renewal, RenewalStatus, Role, Subscription, TempLibrary,
    UserNote, local_date, local_noon, utcnow,
)
from app.services import access_service, actions, gifts, invites, job_runs, labels, meter, notifications, plex_service, push, temp_access
from app.services import broadcast as broadcast_svc
from app.services import subscriptions as sub_svc
from app.services import users as users_svc

router = APIRouter()
danger = APIRouter(dependencies=[Depends(dangerous)], tags=["can't be undone"])

W = Annotated[Writer, Depends(writer)]
Id = Annotated[int, Path(**_ID)]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Day = Annotated[date, Field(ge=date(2000, 1, 1), le=date(2100, 12, 31))]
Periods = Annotated[int, Field(ge=1, le=sub_svc.MAX_PERIODS, description="How many times the plan's duration")]
Titles = Annotated[list[str], Field(min_length=1, max_length=200)]


class Body(BaseModel):
    # A misspelled field must not be ignored in silence.
    model_config = ConfigDict(extra="forbid")


# ---- Checks ----

def _person(session: Session, user_id: int) -> AppUser:
    person = session.get(AppUser, user_id)
    if person is None:
        raise not_found("User")
    if person.role == Role.superadmin:
        raise ApiError(403, "not_allowed", "A superadmin's account can't be changed from the API")
    if not person.is_active:
        raise ApiError(409, "not_possible", "This person was removed from AccessFlow")
    return person


def _subscription(session: Session, person: AppUser) -> Subscription:
    sub = sub_svc.get_current_subscription(session, person.id)
    if sub is None:
        raise ApiError(409, "no_subscription", "This person has no subscription: set a plan first")
    return sub


def _plan(session: Session, plan_id: int) -> Plan:
    plan = session.get(Plan, plan_id)
    if plan is None or not plan.active:
        raise ApiError(422, "invalid_request", "plan_id: no such plan, or no longer offered")
    return plan


def _refused(exc: ValueError) -> ApiError:
    """The services check first and raise before touching anything."""
    return ApiError(409, "not_possible", str(exc))


def _plex_down() -> ApiError:
    return ApiError(502, "plex_unavailable", "Plex did not respond: nothing changed, try again")


def _known(titles: list[str]) -> list[str]:
    try:
        live = {x["title"] for x in plex_service.list_sections()}
    except Exception:  # noqa: BLE001 - can't check them, and Plex wouldn't take them
        raise _plex_down() from None
    titles = list(dict.fromkeys(titles))
    if unknown := [t for t in titles if t not in live]:
        raise ApiError(422, "invalid_request", f"No such library: {', '.join(unknown)}")
    return titles


def _done(w: Writer, person: AppUser) -> s.UserDetail:
    return user_detail(w.session, person)


# ---- Payments ----

class PayBody(Body):
    reference: Text = Field(description="How it was paid, e.g. 'PayPal 1AB23456'. It appears in the reports")
    paid_on: Day | None = Field(None, description="Today if missing; not in the future")
    amount_cents: int | None = Field(
        None, ge=0, description="What was received. If it is not what is due, nothing is recorded")


class PaymentBody(PayBody):
    periods: Periods | None = Field(
        None, description="If missing: those of the renewal already waiting, else 1")


def _pay(w: Writer, background: BackgroundTasks, person: AppUser, renewal: Renewal,
         body: PayBody) -> s.PaymentDone:
    try:
        ok = actions.pay_renewal(
            w.session, w.owner, renewal, body.reference,
            paid_at=local_noon(body.paid_on) if _past(body.paid_on) else None)
    except ValueError as exc:
        raise _refused(exc) from None
    background.add_task(notifications.send_renewal_notice, renewal.id, paid=True)
    return s.PaymentDone(renewal_id=renewal.id, amount_cents=renewal.amount_cents,
                         periods=renewal.periods, access_restored=ok, user=_done(w, person))


def _past(day: date | None, field: str = "paid_on") -> bool:
    today = local_date(utcnow())
    if day is not None and day > today:
        raise ApiError(422, "invalid_request", f"{field}: it is in the future")
    return day is not None and day < today


def _check_amount(body: PayBody, due: int) -> None:
    if body.amount_cents is not None and body.amount_cents != due:
        raise ApiError(409, "amount_mismatch",
                       f"Received {body.amount_cents} cents but {due} are due: nothing was recorded")


@router.post("/users/{user_id}/payments", tags=["payments"],
             summary="Record a payment and extend the subscription (Idempotency-Key required)",
             openapi_extra={"x-idempotency-key": "required"})
def record_payment(user_id: Id, body: PaymentBody, background: BackgroundTasks, w: W) -> s.PaymentDone:
    """Pays the renewal already waiting, or makes one and pays it. Access comes
    back if it was suspended, and the person is told."""
    if w.idempotency_key is None:
        raise ApiError(422, "idempotency_key_required",
                       "Send an Idempotency-Key header (e.g. the transaction id), so that a "
                       "repeated request can't record the payment twice")

    def do():
        person = _person(w.session, user_id)
        sub = _subscription(w.session, person)
        _past(body.paid_on)
        renewal = sub_svc.get_pending_renewal(w.session, sub.id)
        if renewal is not None:
            if body.periods not in (None, renewal.periods):
                raise ApiError(409, "renewal_pending",
                               f"Renewal {renewal.id} for {renewal.periods} period(s) is waiting: "
                               "pay that one, or delete it first")
            _check_amount(body, renewal.amount_cents)
        else:
            periods = body.periods or 1
            plan = w.session.get(Plan, sub.plan_id)
            _check_amount(body, plan.price_cents * periods)
            try:
                renewal = actions.create_renewal(w.session, w.owner, person, sub, periods)
            except ValueError as exc:
                raise _refused(exc) from None
        return _pay(w, background, person, renewal, body)

    return once(w, f"user:{user_id}", do)


class RenewalBody(Body):
    periods: Periods = 1


@router.post("/users/{user_id}/renewals", tags=["payments"],
             summary="Open a renewal to be paid later")
def open_renewal(user_id: Id, w: W, body: RenewalBody = RenewalBody()) -> s.UserDetail:
    def do():
        person = _person(w.session, user_id)
        sub = _subscription(w.session, person)
        if (waiting := sub_svc.get_pending_renewal(w.session, sub.id)) is not None:
            raise ApiError(409, "renewal_pending", f"Renewal {waiting.id} is already waiting")
        try:
            actions.create_renewal(w.session, w.owner, person, sub, body.periods)
        except ValueError as exc:
            raise _refused(exc) from None
        return _done(w, person)

    return once(w, f"user:{user_id}", do)


def _renewal(session: Session, renewal_id: int) -> tuple[Renewal, AppUser]:
    renewal = session.get(Renewal, renewal_id)
    if renewal is None:
        raise not_found("Renewal")
    person = _person(session, session.get(Subscription, renewal.subscription_id).user_id)
    session.refresh(renewal)
    if renewal.status != RenewalStatus.pending:
        raise ApiError(409, "already_paid", "This renewal is already paid")
    return renewal, person


def _owner_of(session: Session, renewal_id: int) -> str:
    renewal = session.get(Renewal, renewal_id)
    sub = session.get(Subscription, renewal.subscription_id) if renewal else None
    return f"user:{sub.user_id}" if sub else f"renewal:{renewal_id}"


@router.post("/renewals/{renewal_id}/pay", tags=["payments"], summary="A waiting renewal was paid")
def pay_renewal(renewal_id: Id, body: PayBody, background: BackgroundTasks, w: W) -> s.PaymentDone:
    def do():
        renewal, person = _renewal(w.session, renewal_id)
        _check_amount(body, renewal.amount_cents)
        return _pay(w, background, person, renewal, body)

    return once(w, _owner_of(w.session, renewal_id), do)


@router.delete("/renewals/{renewal_id}", tags=["payments"], summary="Delete a renewal not paid yet")
def delete_renewal(renewal_id: Id, w: W) -> s.UserDetail:
    def do():
        renewal, person = _renewal(w.session, renewal_id)
        actions.delete_renewal(w.session, w.owner, renewal)
        return _done(w, person)

    return once(w, _owner_of(w.session, renewal_id), do)


# ---- Subscription ----

class PlanBody(Body):
    plan_id: Annotated[int, Field(**_ID)]
    trial_days: int | None = Field(None, ge=1, le=sub_svc.TRIAL_MAX_DAYS, description="Trial plans only")
    paid_from: Day | None = Field(None, description=(
        "Already paid from this day. Needed with `periods` when moving from a trial or free plan to a "
        "paid one that was paid already"))
    periods: Periods = 1


@router.put("/users/{user_id}/plan", tags=["subscription"], summary="Give or change the plan")
def set_plan(user_id: Id, body: PlanBody, w: W) -> s.UserDetail:
    """With no subscription yet, a paid plan is recorded as paid for `periods`.
    From a trial or free plan to a paid one nothing is recorded, unless
    `paid_from` is given: record the payment afterwards. Between paid plans the
    expiry stays and the new price counts from the next renewal.

    A plan by the hour or on credit always starts full and recorded as paid for
    `periods`; between two of the same kind what is left stays."""
    def do():
        person = _person(w.session, user_id)
        plan = _plan(w.session, body.plan_id)
        if body.trial_days is not None and not plan.is_trial:
            raise ApiError(422, "invalid_request", "trial_days: this plan is not a trial")
        current = sub_svc.get_current_subscription(w.session, person.id)
        old = w.session.get(Plan, current.plan_id) if current else None
        paid_to_paid = old is not None and old.is_paid and not (old.is_trial or old.is_unlimited)
        if old is not None and (old.metering or plan.metering):
            same = plan.metering == old.metering and paid_to_paid
            paid_to_paid = same
        starts_full = plan.is_paid and plan.metering is not None and not paid_to_paid
        if (body.paid_from or body.periods != 1) and (not plan.is_paid or paid_to_paid):
            # The page ignores them here; a program would believe they counted.
            raise ApiError(422, "invalid_request",
                           "paid_from, periods: they count only when a paid plan starts")
        _past(body.paid_from, "paid_from")
        if current is not None and body.periods != 1 and body.paid_from is None and not starts_full:
            raise ApiError(422, "invalid_request", "periods: say from when with paid_from")
        actions.set_plan(
            w.session, w.owner, person, plan, trial_days=body.trial_days,
            start=local_noon(body.paid_from) if body.paid_from else None, periods=body.periods)
        return _done(w, person)

    return once(w, f"user:{user_id}", do)


class ExpiryBody(Body):
    expires_on: Day = Field(description="Last day, included")


@router.put("/users/{user_id}/expiry", tags=["subscription"], summary="Correct the expiry date")
def set_expiry(user_id: Id, body: ExpiryBody, w: W) -> s.UserDetail:
    """Only the date: no payment is recorded, and access changes with the daily check."""
    def do():
        person = _person(w.session, user_id)
        actions.set_expiry(w.session, w.owner, _subscription(w.session, person), body.expires_on)
        return _done(w, person)

    return once(w, f"user:{user_id}", do)


class WontRenewBody(Body):
    wont_renew: bool


@router.put("/users/{user_id}/wont-renew", tags=["subscription"],
            summary="They said they won't renew, or changed their mind")
def set_wont_renew(user_id: Id, body: WontRenewBody, w: W) -> s.UserDetail:
    def do():
        person = _person(w.session, user_id)
        sub = _subscription(w.session, person)
        if sub.expiry_at is None:
            raise ApiError(409, "not_possible", "This subscription has no expiry")
        actions.set_wont_renew(w.session, w.owner, sub, body.wont_renew)
        return _done(w, person)

    return once(w, f"user:{user_id}", do)


class LeftBody(Body):
    minutes: int | None = Field(None, ge=0, le=100_000 * 60, description="Plans by the hour")
    credit_cents: int | None = Field(None, ge=0, le=100_000_000, description="Credit plans")


@router.put("/users/{user_id}/left", tags=["subscription"],
            summary="Correct the hours or the credit left")
def set_left(user_id: Id, body: LeftBody, w: W) -> s.UserDetail:
    """The whole amount, not what to add. No payment is recorded: to sell more,
    record a payment. Give the one of the two that the plan counts."""
    def do():
        person = _person(w.session, user_id)
        sub = _subscription(w.session, person)
        kind = w.session.get(Plan, sub.plan_id).metering
        if kind is None:
            raise ApiError(409, "not_possible", "This plan does not count hours or credit")
        value = body.minutes if kind == "hours" else body.credit_cents
        if value is None or (body.minutes is not None and body.credit_cents is not None):
            raise ApiError(422, "invalid_request",
                           f"Give only {'minutes' if kind == 'hours' else 'credit_cents'} for this plan")
        try:
            actions.set_balance(w.session, w.owner, person, sub, value * (60 if kind == "hours" else 1))
        except ValueError as exc:
            raise _refused(exc) from None
        return _done(w, person)

    return once(w, f"user:{user_id}", do)


class HourPriceBody(Body):
    price_per_hour_cents: int | None = Field(
        ge=1, le=meter.MAX_RATE_CENTS, description="null = the plan's price")


@router.put("/users/{user_id}/price-per-hour", tags=["subscription"],
            summary="Their own price per hour, on a credit plan")
def set_price_per_hour(user_id: Id, body: HourPriceBody, w: W) -> s.UserDetail:
    """It counts from now on."""
    def do():
        person = _person(w.session, user_id)
        try:
            actions.set_rate(w.session, w.owner, _subscription(w.session, person),
                             body.price_per_hour_cents)
        except ValueError as exc:
            raise _refused(exc) from None
        return _done(w, person)

    return once(w, f"user:{user_id}", do)


class TrialBody(Body):
    days: int = Field(ge=1, le=sub_svc.TRIAL_MAX_DAYS)
    hours: int = Field(0, ge=0, le=meter.MAX_HOURS, description="To add, on a trial by the hour")


@router.post("/users/{user_id}/trial/extend", tags=["subscription"], summary="More days of trial")
def extend_trial(user_id: Id, body: TrialBody, w: W) -> s.UserDetail:
    def do():
        person = _person(w.session, user_id)
        try:
            actions.extend_trial(w.session, w.owner, person, _subscription(w.session, person), body.days,
                                 body.hours)
        except ValueError as exc:
            raise _refused(exc) from None
        return _done(w, person)

    return once(w, f"user:{user_id}", do)


class GiftBody(Body):
    days: int = Field(0, ge=0, le=gifts.MAX_DAYS)
    hours: int = Field(0, ge=0, le=gifts.MAX_HOURS, description="Plans by the hour")
    credit_cents: int = Field(0, ge=0, le=gifts.MAX_CREDIT_CENTS, description="Credit plans")
    reason: Annotated[str, StringConstraints(strip_whitespace=True, max_length=gifts.MAX_REASON)] = Field(
        "", description="Kept in the activity log, and written in the message")
    notify: bool = Field(False, description="Tell them, on the channels they accept")


@router.post("/users/{user_id}/gift", tags=["subscription"],
             summary="Give days, hours or credit for free (Idempotency-Key required)",
             openapi_extra={"x-idempotency-key": "required"})
def give_time(user_id: Id, body: GiftBody, background: BackgroundTasks, w: W) -> s.UserDetail:
    """Added to what they have, or from today if it had finished: then access
    comes back. Not a payment, so the reports don't count it."""
    if w.idempotency_key is None:
        raise ApiError(422, "idempotency_key_required",
                       "Send an Idempotency-Key header, so that a repeated request can't give twice")

    def do():
        person = _person(w.session, user_id)
        _subscription(w.session, person)
        gift = gifts.Gift(body.days, body.hours, body.credit_cents)
        if not gift:
            raise ApiError(422, "invalid_request", "Say how much: days, hours or credit_cents")
        row = gifts.row(w.session, person, gift, also_ended=True)
        if row.after is None:
            raise ApiError(409, "not_possible", row.why_not[0].upper() + row.why_not[1:])
        if row.gift != gift:
            # The page leaves them out; a program would believe they counted.
            raise ApiError(422, "invalid_request",
                           "Their plan has no use for one of these: days need an expiry date, hours "
                           "and credit_cents a plan that counts them")
        actions.give(w.session, w.owner, row, body.reason)
        if body.notify:
            background.add_task(notifications.send_gift_notices, [row.sub.id])
        return _done(w, person)

    return once(w, f"user:{user_id}", do)


@router.post("/users/{user_id}/reminder", tags=["subscription"],
             summary="Send the expiry reminder now")
def send_reminder(user_id: Id, w: W) -> s.Sent:
    """Every call sends it again, on the channels the person accepts."""
    def do():
        person = _person(w.session, user_id)
        sub = _subscription(w.session, person)
        if sub.expiry_at is None and sub.balance is None:
            raise ApiError(409, "not_possible", "This subscription has no expiry")
        return s.Sent(sent=actions.remind(w.session, w.owner, sub))

    return once(w, f"user:{user_id}", do)


# ---- Access and libraries ----

@router.post("/users/{user_id}/suspend", tags=["access"], summary="Take the libraries away")
def suspend(user_id: Id, w: W) -> s.UserDetail:
    def do():
        person = _person(w.session, user_id)
        if not actions.suspend(w.session, w.owner, person):
            raise _plex_down()
        return _done(w, person)

    return once(w, f"user:{user_id}", do)


@router.post("/users/{user_id}/reactivate", tags=["access"], summary="Give the access back")
def reactivate(user_id: Id, w: W) -> s.UserDetail:
    def do():
        person = _person(w.session, user_id)
        sub = sub_svc.get_current_subscription(w.session, person.id)
        plan = w.session.get(Plan, sub.plan_id) if sub else None
        if plan and plan.metering and meter.over(plan, sub, utcnow()):
            raise ApiError(409, "not_possible",
                           "No hours or credit left, or past the last day: record a payment, or "
                           "correct what is left or the date")
        if not actions.reactivate(w.session, w.owner, person):
            raise _plex_down()
        return _done(w, person)

    return once(w, f"user:{user_id}", do)


class LibrariesBody(Body):
    libraries: Titles = Field(description="The whole list: what is missing is taken away")


@router.put("/users/{user_id}/libraries", tags=["access"], summary="Choose the libraries")
def set_libraries(user_id: Id, body: LibrariesBody, w: W) -> s.UserDetail:
    """If Plex does not take it, the daily check applies it."""
    def do():
        person = _person(w.session, user_id)
        actions.set_libraries(w.session, w.owner, person, _known(body.libraries))
        return _done(w, person)

    return once(w, f"user:{user_id}", do)


class TempBody(Body):
    libraries: Titles
    until: Day = Field(description="Last day, included")
    notify: bool = Field(False, description="Tell the person")


@router.post("/users/{user_id}/temporary-libraries", tags=["access"],
             summary="Libraries on top of the usual ones, up to a day")
def give_temporary(user_id: Id, body: TempBody, background: BackgroundTasks, w: W) -> s.UserDetail:
    def do():
        person = _person(w.session, user_id)
        if body.until < local_date(utcnow()):
            raise ApiError(422, "invalid_request", "until: it is in the past")
        given = temp_access.give(w.session, person, _known(body.libraries), body.until, w.owner.id)
        if not given:
            raise ApiError(409, "not_possible", "This person already has these libraries")
        if body.notify and not person.access_suspended:
            background.add_task(notifications.send_library_given, person.id, given, body.until)
        return _done(w, person)

    return once(w, f"user:{user_id}", do)


@router.delete("/users/{user_id}/temporary-libraries/{temporary_id}", tags=["access"],
               summary="End a temporary library now")
def end_temporary(user_id: Id, temporary_id: Id, w: W) -> s.UserDetail:
    def do():
        person = _person(w.session, user_id)
        row = w.session.get(TempLibrary, temporary_id)
        if row is None or row.user_id != person.id:
            raise not_found("Temporary library")
        temp_access.end_now(w.session, person, temporary_id, w.owner.id)
        return _done(w, person)

    return once(w, f"user:{user_id}", do)


# ---- Notes and labels ----

class NoteBody(Body):
    text: Annotated[str, StringConstraints(
        strip_whitespace=True, min_length=1, max_length=actions.NOTE_MAX_LENGTH)]


@router.post("/users/{user_id}/notes", tags=["notes and labels"], summary="Add a note")
def add_note(user_id: Id, body: NoteBody, w: W) -> s.UserDetail:
    def do():
        person = _person(w.session, user_id)
        actions.add_note(w.session, w.owner, person, body.text)
        return _done(w, person)

    return once(w, f"user:{user_id}", do)


@router.delete("/users/{user_id}/notes/{note_id}", tags=["notes and labels"], summary="Delete a note")
def delete_note(user_id: Id, note_id: Id, w: W) -> s.UserDetail:
    def do():
        person = _person(w.session, user_id)
        note = w.session.get(UserNote, note_id)
        if note is None or note.user_id != person.id:
            raise not_found("Note")
        actions.delete_note(w.session, w.owner, note)
        return _done(w, person)

    return once(w, f"user:{user_id}", do)


class LabelBody(Body):
    label: Annotated[str, StringConstraints(
        strip_whitespace=True, min_length=1, max_length=labels.MAX_LENGTH)]


@router.post("/users/{user_id}/labels", tags=["notes and labels"], summary="Add a label")
def add_label(user_id: Id, body: LabelBody, w: W) -> s.UserDetail:
    def do():
        person = _person(w.session, user_id)
        actions.add_label(w.session, w.owner, person, body.label)
        return _done(w, person)

    return once(w, "labels", do)  # shared by everybody: two at once would make it twice


@router.delete("/users/{user_id}/labels", tags=["notes and labels"], summary="Take a label off")
def remove_label(user_id: Id, label: Annotated[str, Query(min_length=1, max_length=100)],
                 w: W) -> s.UserDetail:
    def do():
        person = _person(w.session, user_id)
        actions.remove_label(w.session, w.owner, person, labels.find(w.session, label))
        return _done(w, person)

    return once(w, "labels", do)


# ---- Invites ----

class InviteBody(Body):
    email: Text
    name: Text
    manager_id: Annotated[int, Field(**_ID)] | None = None
    plan_id: Annotated[int, Field(**_ID)] | None = Field(
        None, description="A paid plan is recorded as paid when they accept")
    trial_days: int | None = Field(None, ge=1, le=sub_svc.TRIAL_MAX_DAYS)
    libraries: Titles | None = Field(None, description="If missing: the plan's, or the default ones")


def _invited(session: Session, row: Invite, sent: bool) -> s.InviteDone:
    return s.InviteDone(id=row.id, email=row.email, name=row.real_name,
                        expires_at=row.expires_at, email_sent=sent)


def _mail(session: Session, row: Invite, resend: bool = False) -> bool:
    try:
        return notifications.notify_invite(session, row, resend=resend)
    except Exception:  # noqa: BLE001 - the invite is good, the answer says there was no email
        actions.log.warning("invite email failed for %s", row.email, exc_info=True)
        return False


@router.post("/invites", tags=["invites"], summary="Invite somebody to the Plex server")
def send_invite(body: InviteBody, w: W) -> s.InviteDone:
    """Always as a plain user. `email_sent` false = invited on Plex, but the
    message explaining what to do was not sent."""
    email = body.email.lower()

    def do():
        session = w.session
        if not users_svc.valid_notify_email(email):
            raise ApiError(422, "invalid_request", "email: not an address")
        if session.exec(select(Invite.id).where(func.lower(Invite.email) == email)
                        .where(Invite.status == InviteStatus.pending)).first():
            raise ApiError(409, "already_invited", "There is already an invite for this address")
        if session.exec(select(AppUser.id).where(func.lower(AppUser.plex_email) == email)
                        .where(AppUser.is_active.is_(True))).first():
            raise ApiError(409, "already_a_user", "Somebody with this address is already here")
        if body.manager_id and body.manager_id not in {
                m.id for m in users_svc.manager_candidates(session)}:
            raise ApiError(422, "invalid_request", "manager_id: not a manager")
        plan = _plan(session, body.plan_id) if body.plan_id else None
        if body.trial_days is not None and not (plan and plan.is_trial):
            raise ApiError(422, "invalid_request", "trial_days: the plan is not a trial")
        titles = _known(body.libraries) if body.libraries else access_service.libraries_of_plan(plan)
        try:
            row = actions.invite(
                session, w.owner, email=body.email, real_name=body.name, manager_id=body.manager_id,
                plan=plan, trial_days=body.trial_days, titles=titles)
        except Exception as exc:  # noqa: BLE001 - whatever Plex says; nothing was recorded
            raise ApiError(502, "plex_refused", f"Plex did not take the invite: {job_runs.describe(exc)}") from None
        return _invited(session, row, _mail(session, row))

    return once(w, f"invite:{email}", do)


def _invite(session: Session, invite_id: int) -> Invite:
    row = session.get(Invite, invite_id)
    if row is None or row.status != InviteStatus.pending:
        raise not_found("Pending invite")
    return row


@router.post("/invites/{invite_id}/extend", tags=["invites"], summary="Another 30 days from today")
def extend_invite(invite_id: Id, w: W) -> s.InviteDone:
    def do():
        row = _invite(w.session, invite_id)
        invites.extend(w.session, row, w.owner.id)
        return _invited(w.session, row, False)

    return once(w, f"invite:{invite_id}", do)


@router.post("/invites/{invite_id}/resend", tags=["invites"], summary="Send the email again")
def resend_invite(invite_id: Id, w: W) -> s.InviteDone:
    def do():
        row = _invite(w.session, invite_id)
        sent = _mail(w.session, row, resend=True)
        actions.audit.record(w.session, w.owner.id, "resend_invite", "invite", invite_id,
                             {"email": row.email, "sent": sent})
        return _invited(w.session, row, sent)

    return once(w, f"invite:{invite_id}", do)


@router.delete("/invites/{invite_id}", tags=["invites"], summary="Withdraw an invite")
def withdraw_invite(invite_id: Id, w: W) -> s.Withdrawn:
    def do():
        problem = actions.withdraw_invite(w.session, w.owner, _invite(w.session, invite_id))
        return s.Withdrawn(withdrawn_on_plex=problem is None)

    return once(w, f"invite:{invite_id}", do)


# ---- Can't be undone: a key needs the extra permission ----

@danger.post("/users/{user_id}/remove-from-plex", summary="Off the Plex server, and out of Overseerr")
def remove_from_plex(user_id: Id, w: W) -> s.UserDetail:
    """They stay in AccessFlow. Their Overseerr account goes with its requests."""
    def do():
        person = _person(w.session, user_id)
        if not actions.remove_from_plex(w.session, w.owner, person):
            raise _plex_down()
        return _done(w, person)

    return once(w, f"user:{user_id}", do)


@danger.delete("/users/{user_id}", summary="Remove a person from AccessFlow")
def delete_user(
    user_id: Id, w: W,
    remove_from_plex: Annotated[bool, Query(description=(
        "Take them off the Plex server too. false = they stay on it with the libraries they have, and "
        "it can only be done from the site afterwards: if you were not told, ask"))],
) -> s.UserDetail:
    """Closes the subscription and drops the renewals still to be paid. Payments
    and notes stay, and the person is still found, with the state `off`. If Plex
    does not respond nothing is done. Their Overseerr account goes in any case."""
    def do():
        person = _person(w.session, user_id)
        try:
            actions.delete_user(w.session, w.owner, person, off_plex=remove_from_plex)
        except actions.PlexDown:
            raise _plex_down() from None
        except users_svc.OrphanError:
            raise ApiError(409, "not_possible", "They still manage somebody: reassign those people first") from None
        return _done(w, person)

    return once(w, f"user:{user_id}", do)


class BroadcastBody(Body):
    message: Annotated[str, StringConstraints(
        strip_whitespace=True, min_length=1, max_length=broadcast_svc.MAX_LENGTH)]
    subject: Annotated[str, StringConstraints(max_length=broadcast_svc.MAX_SUBJECT)] = ""
    roles: list[Role] = Field([], description="All filters empty = everybody")
    states: list[str] = Field([], description=f"Among: {', '.join(x for x in STATES if x != 'off')}")
    plan_ids: list[int] = []
    manager_ids: list[int] = Field([], description="0 = without a manager")
    labels: list[str] = []
    dry_run: bool = Field(True, description="Only say who would receive it. Set false to send")
    expected_recipients: int | None = Field(
        None, ge=1, description="Required to send: the number the dry run gave")


@danger.post("/broadcast", summary="Write to many people at once (Idempotency-Key required to send)",
             openapi_extra={"x-idempotency-key": "to send"})
def send_broadcast(body: BroadcastBody, w: W) -> s.BroadcastDone:
    """First with `dry_run` (the default), then with `dry_run: false` and the
    number of recipients it gave: if it changed meanwhile, nothing is sent.
    `reachable_by` says where each one gets it: empty, or counted in
    `unreachable`, they only see it on the site."""
    if not body.dry_run and w.idempotency_key is None:
        raise ApiError(422, "idempotency_key_required",
                       "Send an Idempotency-Key header, so that a repeated request can't send it twice")

    def do():
        if unknown := set(body.states) - (set(STATES) - {"off"}):
            raise ApiError(422, "invalid_request", f"states: unknown value {', '.join(sorted(unknown))}")
        found = {name: labels.find(w.session, name) for name in body.labels}
        if missing := [name for name, row in found.items() if row is None]:
            # Left out, the filter would be empty: that is everybody.
            raise ApiError(422, "invalid_request", f"labels: nobody has {', '.join(missing)}")
        audience = broadcast_svc.Audience(
            roles=body.roles, states=body.states, plans=body.plan_ids, managers=body.manager_ids,
            labels=[row.id for row in found.values()])
        people = broadcast_svc.recipients(w.session, audience)
        push_ids = push.reachable(w.session)
        who = [s.Reached(id=p.id, name=p.real_name, reachable_by=ways(p, push_ids)) for p in people]
        lost = sum(not p.reachable_by for p in who)
        if body.dry_run:
            return s.BroadcastDone(dry_run=True, recipients=len(who), unreachable=lost, people=who)
        if len(who) != body.expected_recipients:
            raise ApiError(409, "recipients_changed",
                           f"It would reach {len(who)} people, not {body.expected_recipients}: nothing was sent")
        try:
            result = actions.send_broadcast(
                w.session, w.owner, body.message.replace("\r\n", "\n"), " ".join(body.subject.split()),
                audience, f"api:{w.idempotency_key}")
        except IntegrityError:
            w.session.rollback()
            raise ApiError(409, "already_sent", "Already sent with this Idempotency-Key") from None
        return s.BroadcastDone(dry_run=False, unreachable=lost, people=who, **result)

    return once(w, "broadcast", do)

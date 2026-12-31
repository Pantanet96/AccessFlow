"""Read endpoints. No rules of their own: they call the services the pages use,
so the API and the site always agree."""
from datetime import date, datetime, time, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query
from sqlmodel import Session, select

from app import __version__, branding, runtime_config
from app.api import schemas as s
from app.api.deps import Caller, require_key
from app.api.errors import ApiError, not_found
from app.config import get_settings
from app.db import get_session
from app.models import (
    AppUser, Plan, Role, UserNote, from_local, local_date, to_local, utcnow,
)
from app.services import access_service, appreciation, audit, invites, labels, notifications
from app.services import plex_service, push, removals, reports, user_status, viewings, worklist
from app.services import broadcast as broadcast_svc
from app.services import subscriptions as sub_svc
from app.services import users as users_svc

router = APIRouter()

Db = Annotated[Session, Depends(get_session)]
Limit = Annotated[int, Query(ge=1, le=200)]
Offset = Annotated[int, Query(ge=0, le=1_000_000)]
_ID = {"ge": 1, "le": 2**63 - 1}  # past this SQLite fails instead of finding nothing
Month = Annotated[str | None, Query(pattern=r"^20\d\d-(0[1-9]|1[0-2])$", description="YYYY-MM, the current one if missing")]
DayFrom = Annotated[date | None, Query(alias="from", description="First day, included", ge=date(2000, 1, 1), le=date(2100, 1, 1))]
DayTo = Annotated[date | None, Query(alias="to", description="Last day, included", ge=date(2000, 1, 1), le=date(2100, 1, 1))]

STATES = ("active", "soon", "expired", "suspended", "off", "none", "staff")


def _currency() -> str | None:
    return runtime_config.currency()["code"] or None


def _page(rows: list, limit: int, offset: int) -> dict:
    return {"items": rows[offset:offset + limit], "total": len(rows),
            "limit": limit, "offset": offset}


def _day_start(day: date | None, plus: int = 0) -> datetime | None:
    return from_local(datetime.combine(day + timedelta(days=plus), time.min)) if day else None


def _names(session: Session) -> dict[int, str]:
    return dict(session.exec(select(AppUser.id, AppUser.real_name)).all())


def _ref(id_: int | None, names: dict[int, str]) -> s.Ref | None:
    return s.Ref(id=id_, name=names.get(id_, "?")) if id_ else None


# ---- The key and the big picture ----

@router.get("/me", tags=["general"], summary="The key in use and the server")
def whoami(caller: Annotated[Caller, Depends(require_key)]) -> s.Me:
    return s.Me(
        app=branding.app_name(), version=__version__, key=caller.key.name,
        scope=caller.key.scope, allow_danger=caller.key.allow_danger, expires_at=caller.key.expires_at,
        timezone=get_settings().tz, today=local_date(utcnow()), currency=_currency(),
    )


@router.get("/overview", tags=["general"], summary="Where things stand, in one call")
def overview(caller: Annotated[Caller, Depends(require_key)], session: Db) -> s.Overview:
    from app.scheduler import jobs_status

    users = users_svc.list_users_for(session, caller.owner)
    info, _plans = users_svc.subscription_info(session, [u.id for u in users])
    states = [user_status.user_state(u, info.get(u.id)) for u in users]
    board = worklist.build_worklist(session, caller.owner)
    collect = notifications.collectables(session, lookahead=user_status.SOON_DAYS)
    return s.Overview(
        today=local_date(utcnow()),
        people={state: states.count(state) for state in STATES},
        to_collect=len(collect),
        to_collect_cents=sum(r["amount_cents"] for r in collect),
        hours_or_credit_finished=len(board["finished"]),
        pending_renewals=len(board["pending"]),
        pending_renewals_cents=sum(r["renewal"].amount_cents for r in board["pending"]),
        to_remove=len(board["to_remove"]),
        paid_but_suspended=len(board["paid_suspended"]),
        without_subscription=len(board["no_sub"]),
        pending_invites=len(board["invites"]),
        jobs_with_problems=[
            j["id"] for j in jobs_status(session)
            if j["last_run"] and j["last_run"]["status"] in ("failed", "partial")
        ],
        collected_this_month_cents=reports.earnings(session)["current_collected"],
        currency=_currency(),
    )


# ---- People ----

def _user(user: AppUser, info: dict | None, tags: list, names: dict[int, str]) -> dict:
    expiry = info["expiry"] if info else None
    return {
        "id": user.id, "name": user.real_name, "role": user.role.value,
        "state": user_status.user_state(user, info),
        "email": user.plex_email, "plex_username": user.plex_username,
        "notify_email": user.effective_notify_email,
        "manager": _ref(user.manager_id, names),
        "labels": [label.name for label in tags],
        "plan": s.Ref(id=info["plan_id"], name=info["plan"]) if info else None,
        "expires_on": local_date(expiry) if expiry else None,
        "days_left": info["days_left"] if info else None,
        "minutes_left": info["seconds"] // 60 if info and info["seconds"] is not None else None,
        "credit_left_cents": info["credit_cents"] if info else None,
        "wont_renew": bool(info and info["wont_renew"]),
        "access_suspended": user.access_suspended,
        "grace_days": user.grace_days,
        "removed_from_plex_at": user.plex_removed_at,
        "created_at": user.created_at,
        "last_viewed_at": user.last_viewed_at if viewings.enabled() else None,
        "out_of_appreciation": user.out_of_appreciation,
        "viewings_known": viewings.enabled() and user.viewings_checked_at is not None,
    }


@router.get("/users", tags=["people"], summary="People, by name")
def list_users(
    caller: Annotated[Caller, Depends(require_key)],
    session: Db,
    q: Annotated[str, Query(max_length=100, description="Part of the name, email or Plex username")] = "",
    state: Annotated[list[str] | None, Query(description=f"One or more of: {', '.join(STATES)}")] = None,
    role: Annotated[Role | None, Query()] = None,
    label: Annotated[str | None, Query(max_length=100)] = None,
    plan_id: Annotated[int | None, Query(**_ID)] = None,
    manager_id: Annotated[int | None, Query(ge=0, le=_ID["le"], description="0 = without a manager")] = None,
    expires_within: Annotated[int | None, Query(
        ge=0, le=3650, description="Days: active plans that end within them, today included")] = None,
    idle_days: Annotated[int | None, Query(ge=1, le=3650, description=(
        "Have access and watched nothing for at least this many days, or never. "
        "Empty without Tautulli or Tracearr"))] = None,
    limit: Limit = 50,
    offset: Offset = 0,
) -> s.Page[s.User]:
    if unknown := set(state or ()) - set(STATES):
        # Not an empty list: a typo must not look like "nobody".
        raise ApiError(422, "invalid_request",
                       f"state: unknown value {', '.join(sorted(unknown))}. Use {', '.join(STATES)}")
    people = users_svc.list_users_for(session, caller.owner)
    ids = [u.id for u in people]
    info, _plans = users_svc.subscription_info(session, ids)
    tags = labels.by_user(session, ids)
    names = {u.id: u.real_name for u in people}
    today, invites = local_date(utcnow()), appreciation.invited(session)
    needle, wanted = q.strip().casefold(), labels.clean_name(label or "").casefold()

    rows = []
    for u in people:
        row = _user(u, info.get(u.id), tags.get(u.id, []), names)
        if needle and not any(needle in (v or "").casefold() for v in (
                u.real_name, u.plex_email, u.plex_username, u.notify_email)):
            continue
        if state and row["state"] not in state:
            continue
        if role and u.role != role:
            continue
        if label is not None and wanted not in (n.casefold() for n in row["labels"]):
            continue
        if plan_id is not None and (row["plan"] is None or row["plan"].id != plan_id):
            continue
        if manager_id is not None and (u.manager_id or 0) != manager_id:
            continue
        if expires_within is not None and (
                row["days_left"] is None or not 0 <= row["days_left"] <= expires_within):
            continue
        if idle_days is not None and not (
                viewings.enabled() and appreciation.idle_since(u, idle_days, today, invites)):
            continue
        rows.append(row)
    return _page(rows, limit, offset)


@router.get("/users/{user_id}", tags=["people"], summary="One person, with libraries, notes and renewals")
def get_user(user_id: Annotated[int, Path(**_ID)], session: Db) -> s.UserDetail:
    person = session.get(AppUser, user_id)
    if person is None:
        raise not_found("User")
    return user_detail(session, person)


def ways(person: AppUser, push_ids: set[int]) -> list[str]:
    """Where a message reaches this person now: their channels, if the server can use them."""
    off = {name for name, on in (("email", runtime_config.smtp_config()["host"]),
                                 ("telegram", runtime_config.telegram_config()["token"])) if not on}
    return [c.value for c in broadcast_svc.channels(person, push_ids) if c.value not in off]


def user_detail(session: Session, person: AppUser) -> s.UserDetail:
    info, _plans = users_svc.subscription_info(session, [person.id])
    tags = labels.by_user(session, [person.id])
    names = _names(session)
    sub = sub_svc.get_current_subscription(session, person.id)
    plan = session.get(Plan, sub.plan_id) if sub else None
    own = access_service.own_libraries(session, person)
    notes = session.exec(
        select(UserNote).where(UserNote.user_id == person.id).order_by(UserNote.id.desc())
    ).all()
    return s.UserDetail(
        **_user(person, info.get(person.id), tags.get(person.id, []), names),
        subscription_id=sub.id if sub else None,
        price_per_hour_cents=(sub.rate_cents or plan.rate_cents) if plan else None,
        all_libraries=not own, libraries=own,
        temporary_libraries=[
            {"id": t.id, "title": t.title, "until": t.until}
            for t in access_service.temporary(session, person.id)
        ],
        reachable_by=ways(person, push.reachable(session)),
        notes=[
            {"id": n.id, "text": n.text, "author": names.get(n.author_id), "created_at": n.created_at}
            for n in notes
        ],
        renewals=[
            {
                "id": r.id, "status": r.status.value,
                "plan": getattr(session.get(Plan, r.plan_id), "name", None),
                "periods": r.periods, "amount_cents": r.amount_cents, "reference": r.causale,
                "due_on": local_date(r.due_at) if r.due_at else None,
                "paid_at": r.paid_at, "created_at": r.created_at,
            }
            for r in (sub_svc.list_renewals(session, sub.id) if sub else [])
        ],
        currency=_currency(),
    )


# ---- To do ----

@router.get("/collect", tags=["to do"], summary="Who has to pay, most overdue first")
def who_has_to_pay(
    session: Db,
    days: Annotated[int | None, Query(
        ge=0, le=365, description="Look this many days ahead; the weekly digest's setting if missing")] = None,
    limit: Limit = 50,
    offset: Offset = 0,
) -> s.MoneyPage[s.ToCollect]:
    rows = [
        {
            "user_id": r["user_id"], "name": r["user_name"], "subscription_id": r["sub_id"],
            "plan": r["plan_name"], "expires_on": r["expiry_date"],
            "days_left": r["days_left"], "amount_cents": r["amount_cents"],
        }
        for r in notifications.collectables(
            session, lookahead=runtime_config.digest_lookahead() if days is None else days)
    ]
    return _money(rows, limit, offset)


def _money(rows: list[dict], limit: int, offset: int) -> dict:
    return {**_page(rows, limit, offset), "currency": _currency(),
            "total_cents": sum(r["amount_cents"] for r in rows)}


@router.get("/renewals/pending", tags=["to do"], summary="Renewals waiting for their payment")
def pending_renewals(
    caller: Annotated[Caller, Depends(require_key)], session: Db,
    limit: Limit = 50, offset: Offset = 0,
) -> s.MoneyPage[s.PendingRenewal]:
    rows = [
        {
            "id": r["renewal"].id, "user_id": r["user"].id, "name": r["user"].real_name,
            "subscription_id": r["sub"].id, "plan": r["plan"].name if r["plan"] else None,
            "periods": r["renewal"].periods, "amount_cents": r["renewal"].amount_cents,
            "expires_on": local_date(r["sub"].expiry_at) if r["sub"].expiry_at else None,
            "days_left": r["days_left"], "created_at": r["renewal"].created_at,
        }
        for r in worklist.build_worklist(session, caller.owner)["pending"]
    ]
    return _money(rows, limit, offset)


@router.get("/removals", tags=["to do"],
            summary="Subscription over and still member of the Plex server, longest first")
def who_to_remove(session: Db) -> s.Listing[s.ToRemove]:
    return s.Listing(items=[
        s.ToRemove(
            user_id=r["user"].id, name=r["user"].real_name, plan=r["plan"].name,
            expired_on=local_date(r["sub"].expiry_at), days_over=r["days_over"],
            wont_renew=r["sub"].wont_renew, access_suspended=r["user"].access_suspended,
        )
        for r in removals.all_due(session)
    ])


@router.get("/invites", tags=["people"], summary="Invites not accepted yet, first to expire first")
def pending_invites(
    caller: Annotated[Caller, Depends(require_key)], session: Db,
) -> s.Listing[s.Invite]:
    names = _names(session)
    plans = dict(session.exec(select(Plan.id, Plan.name)).all())
    return s.Listing(items=[
        s.Invite(
            id=i.id, email=i.email, name=i.real_name, role=i.intended_role.value,
            manager=_ref(i.manager_id, names), plan=_ref(i.plan_id, plans),
            created_at=i.created_at, expires_at=i.expires_at, days_left=r["days_left"],
        )
        for r in invites.pending_for(session, caller.owner) for i in (r["invite"],)
    ])


# ---- Plans and libraries ----

@router.get("/plans", tags=["catalogue"], summary="Plans, retired ones included")
def list_plans(session: Db) -> s.Plans:
    return s.Plans(currency=_currency(), items=[
        s.Plan(
            id=p.id, name=p.name, active=p.active,
            kind="trial" if p.is_trial else "paid" if p.is_paid else "free",
            duration_months=p.duration_months, duration_days=p.duration_days,
            hours=p.hours, price_per_hour_cents=p.rate_cents,
            when_over=("cut" if p.cut_sharing else "stop") if p.metering else None,
            let_finish=p.let_finish, max_streams=p.max_streams,
            unlimited=p.is_unlimited, price_cents=p.price_cents,
            libraries=access_service._parse(p.libraries),
        )
        for p in sub_svc.list_plans(session, only_active=False)
    ])


@router.get("/libraries", tags=["catalogue"], summary="Libraries on the Plex server")
def list_libraries() -> s.Listing[s.Library]:
    try:
        sections = plex_service.list_sections()
    except Exception:  # noqa: BLE001 - an empty list would read as "no libraries"
        raise ApiError(503, "plex_unavailable", "Plex is not connected or does not respond") from None
    return s.Listing(items=[s.Library(title=x["title"]) for x in sections])


@router.get("/appreciation", tags=["catalogue"],
            summary="How much the contents are appreciated, 0-100, in all and by library")
def appreciation_score(session: Db) -> s.Appreciation:
    result = appreciation.latest(session) if viewings.enabled() else None
    if result is None:
        return s.Appreciation(source=viewings.name() or None)

    def of(row, change) -> dict:
        return {
            "score": row.score, "change": change, "people": row.people, "watchers": row.watchers,
            "come_back": row.back, "go_on": row.goon, "new_titles_watched": row.fresh,
        }
    return s.Appreciation(
        source=viewings.name(), day=result["total"].day,
        total=s.Score(**of(result["total"], result["change"])),
        libraries=[s.LibraryScore(title=x["row"].title, **of(x["row"], x["change"]))
                   for x in result["libraries"]],
        history=[s.ScoreDay(day=r.day, score=r.score) for r in result["history"]],
    )


# ---- Money ----

@router.get("/reports/summary", tags=["money"], summary="One month: collected, to collect, by manager and plan")
def report_summary(session: Db, month: Month = None) -> s.ReportSummary:
    ref = from_local(datetime.strptime(month, "%Y-%m")) if month else utcnow()
    e = reports.earnings(session, ref)
    return s.ReportSummary(
        month=to_local(ref).strftime("%Y-%m"), currency=_currency(),
        collected_cents=e["current_collected"], still_to_collect_cents=e["current_collectable"],
        previous_month_cents=e["prev"], next_month_expected_cents=e["next_projected"],
        renewal_rate=e["renewal_rate"], paying_users=e["paying_users"],
        average_per_user_cents=e["arpu_cents"],
        managers=[
            s.ManagerMonth(
                manager=s.Ref(id=m["id"], name=m["name"]) if m["id"] else None,
                collected_cents=m["current_collected"],
                still_to_collect_cents=m["current_collectable"], paying_users=m["paying_users"],
            )
            for m in reports.manager_totals(session, ref)
        ],
        plans=[s.PlanCount(name=c["name"], active_subscriptions=c["count"])
               for c in reports.plan_counters(session)],
    )


@router.get("/reports/monthly", tags=["money"], summary="Collected month by month, oldest first")
def report_monthly(session: Db, months: Annotated[int, Query(ge=1, le=60)] = 12) -> s.MonthTotals:
    return s.MonthTotals(currency=_currency(), items=reports.monthly_series(session, months))


@router.get("/payments", tags=["money"], summary="Payments recorded, newest first")
def list_payments(
    session: Db, day_from: DayFrom = None, day_to: DayTo = None,
    limit: Limit = 50, offset: Offset = 0,
) -> s.MoneyPage[s.Payment]:
    rows = [
        {
            "paid_at": r["paid_at"], "paid_on": local_date(r["paid_at"]), "user_id": r["user_id"],
            "name": r["user"], "plan": r["plan"], "amount_cents": r["amount_cents"],
            "reference": r["causale"], "collected_by": r["collected_by"] or None,
            "manager": r["manager"] or None,
        }
        for r in reports.paid_renewals(session, _day_start(day_from), _day_start(day_to, 1))
    ]
    return _money(rows, limit, offset)


# ---- What happened ----

@router.get("/audit", tags=["general"], summary="Activity log, newest first")
def activity_log(
    session: Db,
    user_id: Annotated[int | None, Query(description="What they did or was done to them", **_ID)] = None,
    action: Annotated[str | None, Query(max_length=60)] = None,
    day_from: DayFrom = None,
    day_to: DayTo = None,
    before_id: Annotated[int | None, Query(**_ID)] = None,
    limit: Limit = 50,
) -> s.AuditPage:
    # One more than a page, to know whether there is an older one.
    rows = audit.list_recent(
        session, limit=limit + 1, person_id=user_id, action=action,
        since=_day_start(day_from), until=_day_start(day_to, 1), before_id=before_id,
    )
    more, rows = len(rows) > limit, rows[:limit]
    return s.AuditPage(
        next_before_id=rows[-1]["id"] if more else None,
        items=[
            s.AuditEntry(
                id=r["id"], at=r["when"], actor_id=r["actor_id"],
                actor=r["actor"] if r["actor_id"] else None, action=r["action_key"],
                target_type=r["target_type"], target_id=r["target_id"], target=r["target"],
                detail=r["raw"],
            )
            for r in rows
        ],
    )


@router.get("/jobs", tags=["general"], summary="Automatic jobs: last run and next one")
def list_jobs(session: Db) -> s.Listing[s.Job]:
    from app.scheduler import jobs_status

    return s.Listing(items=[
        s.Job(
            id=j["id"], next_run_at=j["next_run"],
            last_run={
                "at": j["last_run"]["at"], "status": j["last_run"]["status"],
                "problems": j["last_run"]["problems"],
            } if j["last_run"] else None,
        )
        for j in jobs_status(session)
    ])

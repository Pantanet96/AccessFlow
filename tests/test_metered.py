"""Plans by the hour and on credit: counting, the end, and what is paid."""
import json
from datetime import timedelta

import pytest
from sqlmodel import select

from app import scheduler
from app.models import (
    AppUser, AuditLog, NotificationLog, Plan, Renewal, Role, Subscription, SubscriptionStatus,
    local_date, utcnow,
)
from app.services import access_service, actions, job_runs, meter, plans as plans_svc, plex_service
from app.services import streams
from app.services import subscriptions as svc
from app.services.plex_service import Stream

H = 3600


@pytest.fixture
def boss(db_session):
    return db_session.exec(select(AppUser).where(AppUser.role == Role.superadmin)).one()


@pytest.fixture
def clock(monkeypatch):
    """Minutes pass when the test says so."""
    streams.reset()
    now = {"t": 1000.0}
    monkeypatch.setattr(streams.time, "monotonic", lambda: now["t"])
    yield now
    streams.reset()


@pytest.fixture
def plex(monkeypatch):
    """What is playing, what was stopped, who lost or got the libraries."""
    class World:
        playing, stopped, asked, unshared, shared = [], [], 0, [], []
        fail = None
    w = World()
    w.playing, w.stopped, w.unshared, w.shared = [], [], [], []

    def read():
        w.asked += 1
        if w.fail:
            raise w.fail
        return list(w.playing)

    def stop(id_, message):
        w.stopped.append((id_, message))
        w.playing = [s for s in w.playing if s.id != id_]
    monkeypatch.setattr(plex_service, "streams", read)
    monkeypatch.setattr(plex_service, "stop_stream", stop)
    monkeypatch.setattr(plex_service, "unshare", lambda e: w.unshared.append(e))
    monkeypatch.setattr(plex_service, "share", lambda e, s=None: w.shared.append(e))
    monkeypatch.setattr(plex_service, "is_owner", lambda e: False)
    return w


@pytest.fixture
def told(monkeypatch):
    sent = []
    monkeypatch.setattr(
        "app.services.mail_service.send_email",
        lambda to, subject, text, **k: sent.append((to, subject, text)) or True)
    return sent


def stream(who, n=1, item="film", paused=False, video=True):
    return Stream(id=f"s{n}", number=n, item=item, user_id=who.plex_account_id or "",
                  username=who.plex_username or "", paused=paused, video=video)


def person(session, name="Ann", **extra):
    u = AppUser(real_name=name, role=Role.user, plex_email=f"{name.lower()}@example.com",
                plex_account_id=str(1000 + len(name) * 7 + ord(name[0])), locale="en",
                notify_via_email=True, **extra)
    session.add(u)
    session.commit()
    return u


def hours_plan(session, hours=20, price=500, **extra):
    return plans_svc.create_plan(
        session, name=f"{hours} hours", plan_type="hours", price_cents=price, hours=hours,
        **{"duration_months": 3, **extra})


def credit_plan(session, price=1000, rate=25, **extra):
    return plans_svc.create_plan(
        session, name="Credit", plan_type="credit", price_cents=price, rate_cents=rate, **extra)


def minutes(session, clock, n, step=60):
    for _ in range(n):
        clock["t"] += step
        streams.watch(session)


# ---- What a plan gives ----

def test_hours_start_full_and_paid(db_session, boss):
    ann = person(db_session)
    actions.set_plan(db_session, boss, ann, hours_plan(db_session), periods=2)
    sub = svc.get_current_subscription(db_session, ann.id)
    assert sub.balance == sub.balance_full == 40 * H
    assert local_date(sub.expiry_at) == local_date(svc.compute_expiry(
        sub.start_at, db_session.get(Plan, sub.plan_id), periods=2))
    paid = db_session.exec(select(Renewal)).one()
    assert (paid.amount_cents, paid.status.value) == (1000, "paid")


def test_credit_without_a_last_day(db_session, boss):
    ann = person(db_session)
    actions.set_plan(db_session, boss, ann, credit_plan(db_session))
    sub = svc.get_current_subscription(db_session, ann.id)
    assert sub.expiry_at is None and sub.balance == 1000 * H
    plan = db_session.get(Plan, sub.plan_id)
    assert meter.seconds_left(plan, sub) == 40 * H
    assert meter.left_text(plan, sub, "it") == "10,00 € (circa 40 h)" or "10,00" in meter.left_text(plan, sub, "it")


@pytest.mark.parametrize("kind,values", [
    ("hours", {}), ("hours", {"hours": 0}), ("credit", {"price_cents": 1000}),
    ("credit", {"rate_cents": 25}),
])
def test_a_plan_that_gives_nothing_is_refused(db_session, kind, values):
    with pytest.raises(plans_svc.PlanNoHours):
        plans_svc.create_plan(db_session, name="x", plan_type=kind, **values)


def test_a_payment_adds_to_what_is_left(db_session, boss, plex):
    ann = person(db_session)
    actions.set_plan(db_session, boss, ann, hours_plan(db_session))
    sub = svc.get_current_subscription(db_session, ann.id)
    sub.balance = 5 * H
    sub.balance_step = meter.LOW
    db_session.commit()
    old = sub.expiry_at
    actions.pay_renewal(db_session, boss, svc.create_renewal(
        db_session, sub, actor_id=boss.id, collected_by=None), "x")
    db_session.refresh(sub)
    assert (sub.balance, sub.balance_full, sub.balance_step) == (25 * H, 25 * H, 0)
    assert sub.expiry_at > old


def test_credit_paid_at_the_old_price_is_what_was_paid(db_session, boss, plex):
    ann, plan = person(db_session), credit_plan(db_session)
    actions.set_plan(db_session, boss, ann, plan)
    sub = svc.get_current_subscription(db_session, ann.id)
    renewal = svc.create_renewal(db_session, sub, actor_id=None, collected_by=None)
    plan.price_cents = 9900
    db_session.commit()
    actions.pay_renewal(db_session, boss, renewal, "x")
    db_session.refresh(sub)
    assert sub.balance == 2000 * H and sub.expiry_at is None


# ---- Changing plan ----

def test_from_monthly_to_hours_and_back(db_session, boss, plex):
    ann, bronze = person(db_session), svc.get_plan_by_slug(db_session, "bronze")
    actions.set_plan(db_session, boss, ann, bronze)
    actions.set_plan(db_session, boss, ann, hours_plan(db_session))
    sub = svc.get_current_subscription(db_session, ann.id)
    assert sub.balance == 20 * H
    assert [r.amount_cents for r in db_session.exec(select(Renewal).order_by(Renewal.id))] == [500, 500]
    # The months to use the hours in are not months paid for.
    actions.set_plan(db_session, boss, ann, bronze)
    db_session.refresh(sub)
    assert sub.balance is None and local_date(sub.expiry_at) == local_date(utcnow())


def test_between_two_hours_plans_what_is_left_stays(db_session, boss):
    ann = person(db_session)
    actions.set_plan(db_session, boss, ann, hours_plan(db_session))
    sub = svc.get_current_subscription(db_session, ann.id)
    sub.balance = 3 * H
    db_session.commit()
    actions.set_plan(db_session, boss, ann, hours_plan(db_session, hours=50, price=1000))
    db_session.refresh(sub)
    assert sub.balance == 3 * H
    assert len(db_session.exec(select(Renewal)).all()) == 1


def test_trial_by_the_hour_then_paid(db_session, boss, clock, plex):
    trial = plans_svc.create_plan(db_session, name="Try", plan_type="trial", hours=10, duration_days=30)
    ann = person(db_session)
    actions.set_plan(db_session, boss, ann, trial)
    sub = svc.get_current_subscription(db_session, ann.id)
    assert trial.is_trial and sub.balance == 10 * H and sub.expiry_at is not None
    assert db_session.exec(select(Renewal)).first() is None
    sub.balance = 0
    db_session.commit()
    streams.watch(db_session)
    db_session.refresh(sub)
    assert sub.status == SubscriptionStatus.expired
    renewal = svc.convert_trial(db_session, sub, hours_plan(db_session), actor_id=boss.id, collected_by=None)
    assert sub.balance == 0 and sub.status == SubscriptionStatus.expired  # nothing until it is paid
    actions.pay_renewal(db_session, boss, renewal, "x")
    db_session.refresh(sub)
    assert sub.balance == 20 * H and sub.status == SubscriptionStatus.active


def test_trial_by_days_goes_on_until_the_hours_are_paid(db_session, boss, clock, plex):
    ann = person(db_session)
    actions.set_plan(db_session, boss, ann, svc.get_plan_by_slug(db_session, "trial"), trial_days=5)
    sub = svc.get_current_subscription(db_session, ann.id)
    end = sub.expiry_at
    svc.convert_trial(db_session, sub, hours_plan(db_session), actor_id=boss.id, collected_by=None)
    assert sub.balance is None and sub.expiry_at == end
    plex.playing = [stream(ann)]
    minutes(db_session, clock, 3)
    assert not plex.stopped


def test_more_hours_for_a_trial_that_ran_out(db_session, boss, plex):
    trial = plans_svc.create_plan(db_session, name="Try", plan_type="trial", hours=2, duration_days=7)
    ann = person(db_session)
    actions.set_plan(db_session, boss, ann, trial)
    sub = svc.get_current_subscription(db_session, ann.id)
    sub.balance = 0
    db_session.commit()
    with pytest.raises(ValueError):
        svc.extend_trial(db_session, sub, 5)
    svc.extend_trial(db_session, sub, 5, hours=3)
    assert sub.balance == 3 * H and sub.status == SubscriptionStatus.active


# ---- Counting ----

def test_only_what_really_plays_is_counted(db_session, boss, clock, plex):
    ann, bob = person(db_session), person(db_session, "Bobby")
    plan = hours_plan(db_session)
    for u in (ann, bob):
        actions.set_plan(db_session, boss, u, plan)
    a, b = (svc.get_current_subscription(db_session, u.id) for u in (ann, bob))
    plex.playing = [stream(ann), stream(bob, 2, paused=True), stream(bob, 3, video=False)]
    streams.watch(db_session)
    assert a.balance == 20 * H  # nobody knows since when
    minutes(db_session, clock, 10)
    db_session.refresh(a), db_session.refresh(b)
    assert a.balance == 20 * H - 600
    assert b.balance == 20 * H
    plex.playing = [stream(ann), stream(ann, 5)]
    minutes(db_session, clock, 1)
    db_session.refresh(a)
    assert a.balance == 20 * H - 720  # two at once


def test_credit_by_the_minute_loses_nothing(db_session, boss, clock, plex):
    ann = person(db_session)
    actions.set_plan(db_session, boss, ann, credit_plan(db_session, rate=25))
    sub = svc.get_current_subscription(db_session, ann.id)
    plex.playing = [stream(ann)]
    streams.watch(db_session)
    minutes(db_session, clock, 60)
    db_session.refresh(sub)
    assert sub.balance == (1000 - 25) * H
    actions.set_rate(db_session, boss, sub, 50)
    minutes(db_session, clock, 60)
    db_session.refresh(sub)
    assert sub.balance == (1000 - 75) * H


def test_a_gap_is_not_all_viewing(db_session, boss, clock, plex):
    ann = person(db_session)
    actions.set_plan(db_session, boss, ann, hours_plan(db_session))
    sub = svc.get_current_subscription(db_session, ann.id)
    plex.playing = [stream(ann)]
    streams.watch(db_session)
    minutes(db_session, clock, 1, step=8 * H)
    db_session.refresh(sub)
    assert sub.balance == 20 * H - streams.MAX_ELAPSED


def test_plex_is_not_asked_when_no_plan_needs_it(db_session, boss, clock, plex):
    ann = person(db_session)
    actions.set_plan(db_session, boss, ann, svc.get_plan_by_slug(db_session, "bronze"))
    hours_plan(db_session)  # exists, nobody has it
    assert streams.watch(db_session) == job_runs.SKIPPED
    assert plex.asked == 0


def test_nothing_about_what_they_watch_is_stored(db_session, boss, clock, plex):
    ann = person(db_session)
    actions.set_plan(db_session, boss, ann, hours_plan(db_session))
    plex.playing = [stream(ann, item="SECRET-TITLE")]
    streams.watch(db_session)
    minutes(db_session, clock, 5)
    for table in (Subscription, AuditLog, NotificationLog, AppUser):
        for row in db_session.exec(select(table)).all():
            assert "SECRET-TITLE" not in str(row.model_dump())


# ---- The end ----

def _almost(session, boss, plan, seconds=60):
    ann = person(session)
    actions.set_plan(session, boss, ann, plan)
    sub = svc.get_current_subscription(session, ann.id)
    sub.balance = seconds * meter.cost(plan, sub)
    sub.balance_step = meter.NEAR
    session.commit()
    return ann, sub


def test_finished_every_stream_is_stopped_and_the_libraries_stay(db_session, boss, clock, plex, told):
    ann, sub = _almost(db_session, boss, hours_plan(db_session))
    plex.playing = [stream(ann)]
    streams.watch(db_session)
    assert not plex.stopped
    minutes(db_session, clock, 1)  # nothing left, and a last minute as a present
    assert not plex.stopped and not told
    minutes(db_session, clock, 1)
    db_session.refresh(sub), db_session.refresh(ann)
    assert [s for s, _ in plex.stopped] == ["s1"] and "all your viewing minutes on" in plex.stopped[0][1]
    assert sub.balance == 0 and sub.status == SubscriptionStatus.expired
    assert local_date(sub.expiry_at) == local_date(utcnow())
    assert not ann.access_suspended and not plex.unshared
    assert [s for _t, s, _x in told] == ["You have used all your viewing minutes on Plex"]
    # They try again: stopped again, told once, one line in the log.
    for n in (2, 3):
        plex.playing = [stream(ann, n)]
        minutes(db_session, clock, 1)
    assert [s for s, _ in plex.stopped] == ["s1", "s2", "s3"]
    assert len(told) == 1
    assert len(db_session.exec(select(AuditLog).where(AuditLog.action == "stream_stopped")).all()) == 1
    # The daily check doesn't take the libraries away either, whatever the grace.
    access_service.reconcile_all(db_session, utcnow() + timedelta(days=60))
    db_session.refresh(ann)
    assert not ann.access_suspended


def test_finished_the_libraries_go_too(db_session, boss, clock, plex, told):
    ann, sub = _almost(db_session, boss, credit_plan(db_session, cut_sharing=True))
    plex.playing = [stream(ann)]
    streams.watch(db_session)
    minutes(db_session, clock, 3)
    db_session.refresh(ann)
    assert plex.stopped and plex.unshared == [ann.plex_email] and ann.access_suspended
    assert "credit" in told[0][1]
    minutes(db_session, clock, 3)
    assert len(plex.unshared) == 1
    renewal = svc.create_renewal(db_session, sub, actor_id=boss.id, collected_by=None)
    assert actions.pay_renewal(db_session, boss, renewal, "x")
    db_session.refresh(ann), db_session.refresh(sub)
    assert not ann.access_suspended and sub.status == SubscriptionStatus.active
    assert sub.expiry_at is None  # back to no last day


def test_plex_refuses_to_take_the_libraries_away(db_session, boss, clock, plex, monkeypatch):
    ann, _sub = _almost(db_session, boss, hours_plan(db_session, cut_sharing=True), seconds=0)

    def no(email):
        raise RuntimeError("down")
    monkeypatch.setattr(plex_service, "unshare", no)
    assert job_runs.run("streams", lambda: streams.watch(db_session), quiet=True) == job_runs.PARTIAL
    monkeypatch.setattr(plex_service, "unshare", lambda e: None)
    minutes(db_session, clock, 1)
    db_session.refresh(ann)
    assert ann.access_suspended


def test_they_finish_what_they_are_watching(db_session, boss, clock, plex):
    ann, sub = _almost(db_session, boss, hours_plan(db_session, let_finish=True, cut_sharing=True))
    plex.playing = [stream(ann, 7, "film")]
    streams.watch(db_session)
    minutes(db_session, clock, 5)
    db_session.refresh(sub)
    assert not plex.stopped and not plex.unshared and json.loads(sub.finishing) == ["7:film"]
    access_service.reconcile_all(db_session, utcnow() + timedelta(days=2))
    assert not plex.unshared
    plex.playing = [stream(ann, 7, "film"), stream(ann, 8, "other")]
    minutes(db_session, clock, 1)
    assert [s for s, _ in plex.stopped] == ["s8"]
    plex.playing = [stream(ann, 7, "next episode")]  # same player, another thing
    minutes(db_session, clock, 1)
    assert plex.stopped[-1][0] == "s7" and not plex.unshared  # the message first
    minutes(db_session, clock, 1)
    db_session.refresh(sub), db_session.refresh(ann)
    assert sub.finishing is None and ann.access_suspended


def test_the_last_day_ends_it_too(db_session, boss, clock, plex, told):
    ann = person(db_session, grace_days=10)
    actions.set_plan(db_session, boss, ann, hours_plan(db_session))
    sub = svc.get_current_subscription(db_session, ann.id)
    sub.expiry_at = utcnow() - timedelta(days=1)
    db_session.commit()
    plex.playing = [stream(ann)]
    streams.watch(db_session)
    db_session.refresh(sub)
    assert plex.stopped and sub.status == SubscriptionStatus.expired and sub.balance == 20 * H
    assert not told  # the usual reminders by date say it


def test_notices_once_each(db_session, boss, clock, plex, told):
    ann = person(db_session)
    actions.set_plan(db_session, boss, ann, hours_plan(db_session, hours=4))
    sub = svc.get_current_subscription(db_session, ann.id)
    sub.balance = 49 * 60
    db_session.commit()
    plex.playing = [stream(ann)]
    streams.watch(db_session)
    minutes(db_session, clock, 60)
    subjects = [s for _t, s, _x in told]
    assert subjects == ["4 hours plan: 48 min left", "4 hours plan: 30 min left", "You have used all your viewing minutes on Plex"]


def test_the_manual_end_does_not_wait_for_the_reminders(db_session, boss, clock, plex, told):
    from app.services import notifications
    ann, sub = _almost(db_session, boss, hours_plan(db_session), seconds=0)
    streams.watch(db_session)
    told.clear()
    notifications.run_expiry_scan(db_session)
    assert not told  # "expires today" would be wrong
    assert notifications.notify_expiry_manual(db_session, sub) == 1
    assert told[0][1] == "You have used all your viewing minutes on Plex"


# ---- Plex Pass and Plex away ----

def test_without_plex_pass_it_says_so(db_session, boss, clock, plex, monkeypatch):
    ann, _sub = _almost(db_session, boss, hours_plan(db_session), seconds=0)

    def no(*a):
        raise plex_service.PlexPassNeeded("no")
    monkeypatch.setattr(plex_service, "stop_stream", no)
    plex.playing = [stream(ann)]
    assert job_runs.run("streams", lambda: streams.watch(db_session), quiet=True) == job_runs.PARTIAL
    run = job_runs.last_run(db_session, "streams")
    assert [p["kind"] for p in run["problems"]] == ["plex_pass_needed"]


def test_plex_restarting_is_not_a_problem(db_session, boss, clock, plex):
    actions.set_plan(db_session, boss, person(db_session), hours_plan(db_session))
    plex.fail = ConnectionError("x")
    got = [job_runs.run("streams", lambda: streams.watch(db_session), quiet=True) for _ in range(6)]
    assert got == ["ok"] * 4 + ["failed"] * 2
    plex.fail = None
    assert job_runs.run("streams", lambda: streams.watch(db_session), quiet=True) == "ok"


def test_the_outcome_is_not_written_every_minute(db_session, monkeypatch):
    saved = []
    job_runs.forget_unsaved()
    monkeypatch.setattr(job_runs, "_save", lambda job, entry: saved.append(entry["status"]))
    for outcome in ("skipped",) * 5 + (None,) * 5 + ("failed",) + (None,) * 3:
        job_runs.run("streams", lambda o=outcome: o, quiet=True)
    assert saved == ["skipped", "ok", "failed", "ok"]
    job_runs.forget_unsaved()


def test_what_plex_answers(monkeypatch):
    import xml.etree.ElementTree as ET
    xml = """<MediaContainer size="4">
      <Video sessionKey="12" ratingKey="99" type="movie"><User id="55" title="ann"/>
        <Player state="playing"/><Session id="abc"/></Video>
      <Track sessionKey="13" ratingKey="7" type="track"><User id="55" title="ann"/>
        <Player state="paused"/><Session id="def"/></Track>
      <Video sessionKey="14" ratingKey="8"><User id="1" title="own"/><Player state="buffering"/></Video>
      <Video sessionKey="" ratingKey=""><Session id="x"/></Video>
    </MediaContainer>"""
    asked = []

    class Server:
        def query(self, path):
            asked.append(path)
            return ET.fromstring(xml)
    monkeypatch.setattr(plex_service, "_server", lambda: Server())
    got = plex_service.streams()
    assert got == [
        Stream("abc", 12, "99", "55", "ann", False, True), Stream("def", 13, "7", "55", "ann", True, False)]
    plex_service.stop_stream("abc", "Ore finite & basta")
    assert asked[-1].startswith("/status/sessions/terminate?") and "sessionId=abc" in asked[-1]
    assert "%26" in asked[-1]


@pytest.mark.parametrize("error,raised", [
    ("Unauthorized", plex_service.PlexPassNeeded), ("(403) forbidden", plex_service.PlexPassNeeded),
    ("NotFound", None), ("(500) x", plex_service.BadRequest),
])
def test_what_plex_answers_to_a_stop(monkeypatch, error, raised):
    from plexapi import exceptions

    class Server:
        def query(self, path):
            raise getattr(exceptions, error)("x") if hasattr(exceptions, error) else exceptions.BadRequest(error)
    monkeypatch.setattr(plex_service, "_server", lambda: Server())
    if raised is None:
        plex_service.stop_stream("a", "b")
    else:
        with pytest.raises(raised):
            plex_service.stop_stream("a", "b")


# ---- Streams at the same time ----

def test_the_newest_over_the_limit_is_stopped(db_session, boss, clock, plex):
    plan = svc.get_plan_by_slug(db_session, "bronze")
    plan.max_streams = 2
    db_session.commit()
    ann = person(db_session)
    actions.set_plan(db_session, boss, ann, plan)
    plex.playing = [stream(ann, 30), stream(ann, 9), stream(ann, 10), stream(ann, 31, paused=True),
                    stream(ann, 32, video=False)]
    streams.watch(db_session)
    assert not plex.stopped  # moving from one screen to another
    minutes(db_session, clock, 1)
    assert plex.stopped == [("s30", "Your plan allows 2 stream(s) at the same time.")]
    minutes(db_session, clock, 5)
    assert len(plex.stopped) == 1
    sub = svc.get_current_subscription(db_session, ann.id)
    assert sub.balance is None  # nothing is counted


def test_a_moment_over_the_limit_is_fine(db_session, boss, clock, plex):
    plan = svc.get_plan_by_slug(db_session, "bronze")
    plan.max_streams = 1
    db_session.commit()
    ann = person(db_session)
    actions.set_plan(db_session, boss, ann, plan)
    for _ in range(3):
        plex.playing = [stream(ann, 1), stream(ann, 2)]
        minutes(db_session, clock, 1)
        plex.playing = [stream(ann, 2)]
        minutes(db_session, clock, 1)
    assert not plex.stopped


# ---- The pages ----

def test_pages(client, db_session, login_as, boss, plex):
    ann = person(db_session)
    login_as(client, boss.id)
    form = {"name": "Twenty", "plan_type": "hours", "price": "5", "hours": "20", "duration_months": "3",
            "at_end": "cut", "let_finish": "true", "max_streams": "2"}
    assert client.post("/plans", data=form, follow_redirects=False).status_code == 303
    assert client.post("/plans", data={**form, "hours": ""}).status_code == 400
    client.post("/plans", data={"name": "Pay as you go", "plan_type": "credit", "price": "10", "rate": "0,25"})
    twenty, credit = (db_session.exec(select(Plan).where(Plan.name == n)).one()
                      for n in ("Twenty", "Pay as you go"))
    assert (twenty.hours, twenty.cut_sharing, twenty.let_finish, twenty.max_streams) == (20, True, True, 2)
    assert (credit.rate_cents, credit.price_cents, credit.cut_sharing) == (25, 1000, False)
    page = client.get("/plans").text
    assert "Plex Pass" in page
    client.post(f"/plans/{credit.id}/edit", data={
        "name": "Payg", "price": "10", "rate": "0.30", "active": "on", "max_streams": ""})
    db_session.refresh(credit)
    assert credit.rate_cents == 30 and credit.metering == "credit"

    for plan, field, value, left in (
            (twenty, {"hours": "3", "minutes": "20"}, 3 * H + 1200, "3 h 20 min"),
            (credit, {"credit": "2,50"}, 250 * H, "2.50")):
        client.post(f"/users/{ann.id}/subscription/plan", data={"plan_slug": plan.slug})
        sub = svc.get_current_subscription(db_session, ann.id)
        assert client.post(f"/subscriptions/{sub.id}/balance", data=field,
                           follow_redirects=False).status_code == 303
        db_session.refresh(sub)
        assert sub.balance == value
        for url in (f"/users/{ann.id}/subscription", "/users"):
            assert left in client.get(url, headers={"Accept-Language": "en"}, cookies={"locale": "en"}).text
        for bad in ({"hours": "-1", "credit": "-1"}, {"hours": "x", "credit": "nan"},
                    {"hours": "1", "minutes": "99", "credit": "inf"}):
            assert client.post(f"/subscriptions/{sub.id}/balance", data=bad).status_code == 400
        login_as(client, ann.id)
        assert client.post(f"/subscriptions/{sub.id}/balance", data=field).status_code == 403
        assert client.post(f"/subscriptions/{sub.id}/rate", data={"rate": "0.01"}).status_code == 403
        assert left in client.get("/", cookies={"locale": "en"}).text
        login_as(client, boss.id)
    assert client.post(f"/subscriptions/{sub.id}/rate", data={"rate": "0.10"},
                       follow_redirects=False).status_code == 303
    db_session.refresh(sub)
    assert sub.rate_cents == 10
    client.post(f"/subscriptions/{sub.id}/rate", data={"rate": ""})
    db_session.refresh(sub)
    assert sub.rate_cents is None
    for page in ("/", "/requests", "/reports", "/settings?group=jobs", "/audit"):
        assert client.get(page).status_code == 200, page


def test_every_minute_is_a_job_of_its_own():
    job = scheduler.job_by_id("streams")
    assert scheduler._trigger_for(job).interval == timedelta(minutes=1)
    with scheduler.jobs_paused() as free:
        assert free

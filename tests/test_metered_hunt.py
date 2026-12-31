"""Hours and credit: what went wrong when looked for."""
import threading
from datetime import timedelta

import pytest
from sqlalchemy import update
from sqlmodel import Session, select

from app.models import AppUser, Plan, Renewal, Subscription, SubscriptionStatus, local_date, utcnow
from app.services import actions, gifts, job_runs, meter, notifications, plans as plans_svc, plex_service
from app.services import streams
from app.services import subscriptions as svc
from tests.test_metered import (  # noqa: F401 - fixtures
    H, boss, clock, credit_plan, hours_plan, minutes, person, plex, stream, told,
)


def ends(session, clock, sub, left=30):
    sub.balance = left
    session.commit()
    minutes(session, clock, 3)
    session.refresh(sub)
    assert sub.status == SubscriptionStatus.expired


def on(session, boss, plan, **extra):
    ann = person(session, **extra)
    actions.set_plan(session, boss, ann, plan)
    return ann, svc.get_current_subscription(session, ann.id)


def test_finished_is_said_once(db_session, boss, clock, plex, told):  # noqa: F811
    ann, sub = on(db_session, boss, hours_plan(db_session))
    plex.playing = [stream(ann)]
    ends(db_session, clock, sub)
    finished = len(told)
    assert finished
    for day in (0, 1):
        notifications.run_expiry_scan(db_session, utcnow() + timedelta(days=day))
        assert len(told) == finished


def test_the_later_reminders_still_go(db_session, boss, clock, plex, told, monkeypatch):  # noqa: F811
    monkeypatch.setattr(notifications.runtime_config, "reminder_schedule",
                        lambda: {"before": [3], "after": [0, -3]})
    ann, sub = on(db_session, boss, hours_plan(db_session))
    plex.playing = [stream(ann)]
    ends(db_session, clock, sub)
    finished = len(told)
    notifications.run_expiry_scan(db_session, utcnow() + timedelta(days=3))
    assert len(told) == finished + 1


def test_over_by_date_does_not_speak_of_hours(db_session, boss, clock, plex):  # noqa: F811
    ann, sub = on(db_session, boss, hours_plan(db_session))
    sub.expiry_at = utcnow() - timedelta(days=2)
    db_session.commit()
    plex.playing = [stream(ann)]
    minutes(db_session, clock, 1)
    (_id, text), = plex.stopped
    assert "minutes" not in text and "expired" in text


def test_a_payment_while_plex_answers_is_not_undone(db_session, boss, clock, plex, told, monkeypatch):  # noqa: F811
    ann, sub = on(db_session, boss, hours_plan(db_session))
    sub.balance = 0
    db_session.commit()
    sub_id, plan_id = sub.id, sub.plan_id

    def pays():
        with Session(db_session.get_bind()) as other:
            mine = other.get(Subscription, sub_id)
            renewal = svc.create_renewal(other, mine, actor_id=None, collected_by=None)
            svc.mark_renewal_paid(other, renewal, causale="cash")
        return [stream(ann)]
    monkeypatch.setattr(plex_service, "streams", pays)
    minutes(db_session, clock, 1)
    db_session.expire_all()
    sub = db_session.get(Subscription, sub_id)
    assert sub.balance == db_session.get(Plan, plan_id).hours * H
    assert sub.status == SubscriptionStatus.active and sub.balance_step == 0
    assert local_date(sub.expiry_at) > local_date(utcnow())
    assert not plex.stopped and not told


def test_a_payment_in_the_very_moment_of_the_end(db_session, boss, clock, plex, told, monkeypatch):  # noqa: F811
    ann, sub = on(db_session, boss, hours_plan(db_session))
    sub.balance = 0
    db_session.commit()
    sub_id, real = sub.id, meter.over

    def pays_after(plan, s, now):
        ended = real(plan, s, now)
        if ended:
            with db_session.get_bind().begin() as other:
                other.execute(update(Subscription).where(Subscription.id == sub_id).values(
                    balance=5 * H, balance_step=0, status=SubscriptionStatus.active))
        return ended
    monkeypatch.setattr(streams.meter, "over", pays_after)
    plex.playing = [stream(ann)]
    minutes(db_session, clock, 1)
    db_session.expire_all()
    sub = db_session.get(Subscription, sub_id)
    assert (sub.balance, sub.balance_step, sub.status) == (5 * H, 0, SubscriptionStatus.active)
    assert not plex.stopped and not told


def test_plex_pass_missing_stays_on_the_home_page(db_session, boss, clock, plex, monkeypatch):  # noqa: F811
    ann, sub = on(db_session, boss, hours_plan(db_session))
    sub.balance = 0
    db_session.commit()

    def refuses(*_a):
        raise plex_service.PlexPassNeeded("no")
    monkeypatch.setattr(plex_service, "stop_stream", refuses)
    plex.playing = [stream(ann)]

    def run():
        clock["t"] += 60
        return job_runs.run("t", lambda: streams.watch(db_session))
    assert run() == job_runs.PARTIAL
    plex.playing = []
    assert run() == job_runs.PARTIAL  # still true, though nobody is watching now
    clock["t"] += 25 * 3600
    assert run() == job_runs.OK


def test_a_finished_trial_made_paid_is_not_told_again(db_session, boss, clock, plex, told):  # noqa: F811
    trial = plans_svc.create_plan(db_session, name="T", plan_type="trial", duration_days=7, hours=2)
    ann, sub = on(db_session, boss, trial)
    plex.playing = [stream(ann)]
    ends(db_session, clock, sub)
    finished = len(told)
    svc.convert_trial(db_session, sub, credit_plan(db_session), actor_id=boss.id, collected_by=None)
    minutes(db_session, clock, 3)
    assert len(told) == finished
    renewal = db_session.exec(select(Renewal)).one()
    actions.pay_renewal(db_session, boss, renewal, "cash")
    db_session.refresh(sub)
    assert (sub.balance, sub.balance_step, sub.status) == (1000 * H, 0, SubscriptionStatus.active)


def test_a_gift_gives_no_last_day_to_who_had_none(db_session, boss, clock, plex):  # noqa: F811
    ann, sub = on(db_session, boss, credit_plan(db_session))
    plex.playing = [stream(ann)]
    ends(db_session, clock, sub)
    gift = gifts.Gift(days=7, credit_cents=500)
    row = gifts.row(db_session, ann, gift, also_ended=True)
    assert row.gift == gifts.Gift(credit_cents=500)
    actions.give(db_session, boss, row)
    db_session.refresh(sub)
    assert sub.expiry_at is None and sub.status == SubscriptionStatus.active
    assert not gifts.row(db_session, ann, gifts.Gift(days=7), also_ended=True).after


def test_from_paid_hours_to_a_trial_by_the_hour(db_session, boss):  # noqa: F811
    ann, sub = on(db_session, boss, hours_plan(db_session, duration_months=None))
    assert sub.expiry_at is None
    trial = plans_svc.create_plan(db_session, name="T", plan_type="trial", duration_days=7, hours=2)
    actions.set_plan(db_session, boss, ann, trial)
    db_session.refresh(sub)
    assert (local_date(sub.expiry_at) - local_date(utcnow())).days == 7
    assert sub.balance == 2 * H


def test_over_by_date_another_hours_plan_does_not_look_active(db_session, boss, clock, plex):  # noqa: F811
    ann, sub = on(db_session, boss, hours_plan(db_session))
    sub.expiry_at = utcnow() - timedelta(days=2)
    db_session.commit()
    minutes(db_session, clock, 1)
    actions.set_plan(db_session, boss, ann, hours_plan(db_session, hours=50))
    db_session.refresh(sub)
    assert sub.status == SubscriptionStatus.expired


def test_pausing_for_days_is_not_finishing(db_session, boss, clock, plex):  # noqa: F811
    ann, sub = on(db_session, boss, hours_plan(db_session, let_finish=True, cut_sharing=True))
    plex.playing = [stream(ann)]
    ends(db_session, clock, sub)
    assert not plex.stopped and not ann.access_suspended
    plex.playing = [stream(ann, paused=True)]
    sub.expiry_at = utcnow() - timedelta(days=3)
    db_session.commit()
    minutes(db_session, clock, 2)
    db_session.refresh(ann)
    assert plex.stopped and ann.access_suspended


def test_no_reactivating_what_would_be_cut_in_a_minute(client, db_session, login_as, boss, clock, plex):  # noqa: F811
    ann, sub = on(db_session, boss, hours_plan(db_session, cut_sharing=True))
    sub.expiry_at = utcnow() - timedelta(days=2)
    db_session.commit()
    minutes(db_session, clock, 1)
    db_session.refresh(ann)
    assert ann.access_suspended
    login_as(client, boss.id)
    client.cookies.set("locale", "en")
    page = client.get(f"/users/{ann.id}/subscription").text
    assert "Reactivate access" not in page
    client.post(f"/users/{ann.id}/subscription/expiry",
                data={"expiry_date": (local_date(utcnow()) + timedelta(days=5)).isoformat()})
    assert "Reactivate access" in client.get(f"/users/{ann.id}/subscription").text


def test_odd_numbers_in_a_plan(client, db_session, login_as, boss, plex):  # noqa: F811
    login_as(client, boss.id)
    n = 0
    for kind in ("paid", "hours", "credit", "trial"):
        for field in ("price", "duration_months", "duration_days", "hours", "rate", "max_streams"):
            for value in ("9" * 25, "-5", "nan", "inf", "", "²", "٣"):
                n += 1
                form = {"name": f"Odd{n}", "plan_type": kind, "price": "5", "duration_months": "1",
                        "hours": "2", "rate": "0.5", field: value}
                r = client.post("/plans", data=form, follow_redirects=False)
                assert r.status_code in (303, 400), form
                plan = db_session.exec(select(Plan).where(Plan.name == f"Odd{n}")).first()
                if plan is not None:
                    svc.compute_expiry(utcnow(), plan, periods=svc.MAX_PERIODS)
                    if plan.metering:
                        assert 0 < meter.grant(plan, svc.MAX_PERIODS) < 2 ** 63
    assert client.get("/plans").status_code == 200


def test_payments_gifts_and_minutes_at_once(db_session, boss, clock, plex, told):  # noqa: F811
    """Each adds to, or takes from, what is left: none may undo the others."""
    ann, sub = on(db_session, boss, hours_plan(db_session))
    ann_id, boss_id, sub_id, bind = ann.id, boss.id, sub.id, db_session.get_bind()
    plex.playing = [stream(ann)]
    db_session.commit()
    failed = []

    def often(times, do):
        def run():
            try:
                for _ in range(times):
                    with Session(bind) as s:
                        do(s, s.get(AppUser, ann_id), s.get(AppUser, boss_id))
            except Exception as exc:  # noqa: BLE001
                failed.append(exc)
        return threading.Thread(target=run)

    def watch(s, _ann, _boss):
        clock["t"] += 60
        streams.watch(s)

    def gift(s, u, b):
        actions.give(s, b, gifts.row(s, u, gifts.Gift(hours=1), also_ended=True))

    def pay(s, u, b):
        mine = svc.get_current_subscription(s, u.id)
        actions.pay_renewal(s, b, actions.create_renewal(s, b, u, mine, 1), "cash")

    threads = [often(40, watch), often(12, gift), often(12, pay)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not failed
    db_session.expire_all()
    assert db_session.get(Subscription, sub_id).balance == (20 + 12 + 12 * 20) * H - 39 * 60


@pytest.mark.parametrize("late", [0, 59])  # seconds after the reading before
def test_nobody_gets_less_than_they_paid_for(db_session, boss, clock, plex, late):  # noqa: F811
    ann, sub = on(db_session, boss, hours_plan(db_session))
    sub.balance = 3 * 60
    db_session.commit()
    streams.watch(db_session)
    started = clock["t"] + late
    plex.playing = [stream(ann)]
    while not plex.stopped:
        minutes(db_session, clock, 1)
    assert 3 * 60 <= clock["t"] - started <= 4 * 60


def test_readings_a_second_short_do_not_give_a_minute_more(db_session, boss, clock, plex):  # noqa: F811
    ann, sub = on(db_session, boss, hours_plan(db_session))
    sub.balance = 3 * 60
    db_session.commit()
    streams.watch(db_session)
    plex.playing = [stream(ann)]
    minutes(db_session, clock, 1, step=59)
    minutes(db_session, clock, 2)
    db_session.refresh(sub)
    assert sub.balance == 0 and not plex.stopped
    minutes(db_session, clock, 1)
    assert plex.stopped


def test_the_message_is_seen_before_the_libraries_go(db_session, boss, clock, plex):  # noqa: F811
    """On the real Plex: taken away at once, the player froze without a word."""
    ann, sub = on(db_session, boss, hours_plan(db_session, cut_sharing=True))
    plex.playing = [stream(ann)]
    ends(db_session, clock, sub)
    assert len(plex.stopped) == 1 and not plex.unshared
    plex.playing = [stream(ann, 2)]  # they try again: no second wait
    minutes(db_session, clock, 1)
    db_session.refresh(ann)
    assert len(plex.stopped) == 2 and len(plex.unshared) == 1 and ann.access_suspended


def test_nobody_watching_or_no_plex_pass_the_libraries_go_at_once(db_session, boss, clock, plex, monkeypatch):  # noqa: F811
    ann, sub = on(db_session, boss, hours_plan(db_session, cut_sharing=True))
    sub.balance = 0
    db_session.commit()

    def refuses(*_a):
        raise plex_service.PlexPassNeeded("no")
    monkeypatch.setattr(plex_service, "stop_stream", refuses)
    plex.playing = [stream(ann)]
    minutes(db_session, clock, 1)
    assert len(plex.unshared) == 1


@pytest.mark.parametrize("locale", ["it", "en", "fr", "de", "es", "pt"])
@pytest.mark.parametrize("credit", [True, False])
def test_the_end_says_on_which_server(db_session, locale, credit):
    from app.services import notification_templates as nt, push_texts

    ctx = {**nt.SAMPLE_CTX, "credit": credit, "server_name": "casa_di <Leo>"}
    subject, html, _plain = nt.render_email(db_session, "user_time_over", locale, ctx)
    assert "casa_di <Leo>" in subject
    assert "casa_di &lt;Leo&gt;" in html and "<Leo>" not in html
    assert r"casa\_di" in nt.render_telegram(db_session, "user_time_over", locale, ctx)
    assert "casa_di <Leo>" in push_texts.payload("user_time_over", locale, ctx)["body"]


def _home(client, login_as, who):
    client.cookies.set("locale", "en")
    login_as(client, who.id)
    return " ".join(client.get("/").text.split())


def test_who_has_finished_is_on_the_home_page(client, db_session, login_as, boss, clock, plex, told):  # noqa: F811
    from app.models import Role
    from app.services.worklist import build_worklist

    def staff(name, role=Role.moderator):
        u = AppUser(real_name=name, role=role)
        db_session.add(u)
        db_session.commit()
        return u

    theirs, other, admin = staff("Theirs"), staff("Other"), staff("Adm", Role.admin)
    ann, sub = on(db_session, boss, hours_plan(db_session))
    bob = person(db_session, "Bob")
    actions.set_plan(db_session, boss, bob, credit_plan(db_session))
    for u in (ann, bob):
        u.manager_id = theirs.id
    db_session.commit()
    assert build_worklist(db_session, boss)["finished"] == []
    plex.playing = [stream(ann)]
    ends(db_session, clock, sub)

    for viewer in (boss, admin, theirs):
        board = build_worklist(db_session, viewer)
        assert [r["user"].id for r in board["finished"]] == [ann.id]
        assert board["to_collect"] == []  # said once
    assert build_worklist(db_session, other)["finished"] == []

    page = _home(client, login_as, theirs)
    assert "Minutes or credit finished (1)" in page
    assert "Minutes finished" in page and "Renewal requested" not in page
    assert "Minutes or credit finished" not in _home(client, login_as, other)

    db_session.refresh(sub)
    renewal = svc.create_renewal(db_session, sub, actor_id=None, collected_by=None)
    board = build_worklist(db_session, boss)
    assert board["finished"][0]["renewal"].id == renewal.id and len(board["pending"]) == 1
    assert "Renewal requested" in _home(client, login_as, theirs)
    actions.pay_renewal(db_session, boss, renewal, "cash")
    assert build_worklist(db_session, boss)["finished"] == []

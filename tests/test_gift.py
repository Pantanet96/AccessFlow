"""Time for free: who gets it, once, and that it is never income."""
import re
from datetime import timedelta

import pytest
from sqlmodel import select

from app.models import (
    AppUser, AuditLog, NotificationLog, Plan, Renewal, Role, Subscription, SubscriptionStatus,
    local_date, utcnow,
)
from app.services import actions, gifts, meter, notification_preview, plex_service
from app.services import subscriptions as svc
from tests.test_api_write import API, _error, _send, keys  # noqa: F401
from tests.test_metered import H, boss, credit_plan, hours_plan, person, plex, told  # noqa: F401


@pytest.fixture(autouse=True)
def english(client):
    client.cookies.set("locale", "en")


def give(client, ids, confirm=True, **form):
    page = client.post("/gift", data={"ids": ids, "step": "preview", **form})
    if not confirm:
        return page
    return client.post("/gift", data={**hidden(page.text), "ids": ids, "step": "send"})


def hidden(html):
    form = html[html.index('id="giftForm"'):]
    return dict(re.findall(r'<input type="hidden" name="(\w+)" value="([^"]*)"', form))


def sub_of(session, user):
    session.expire_all()
    return svc.get_current_subscription(session, user.id)


@pytest.fixture
def people(db_session, boss):  # noqa: F811
    """One of each kind."""
    by = {n: person(db_session, n) for n in
          ("Monthly", "Hourly", "Credit", "Friend", "Nobody", "Ended", "Gone", "Usedup")}
    plan = {
        "Monthly": svc.get_plan_by_slug(db_session, "bronze"), "Ended": svc.get_plan_by_slug(db_session, "bronze"),
        "Gone": svc.get_plan_by_slug(db_session, "bronze"), "Hourly": hours_plan(db_session),
        "Credit": credit_plan(db_session), "Friend": svc.get_plan_by_slug(db_session, "family_friends")}
    plan["Usedup"] = plan["Hourly"]
    for name, p in plan.items():
        actions.set_plan(db_session, boss, by[name], p)
    ended = svc.get_current_subscription(db_session, by["Ended"].id)
    ended.expiry_at, ended.status = utcnow() - timedelta(days=9), SubscriptionStatus.expired
    by["Ended"].access_suspended = True
    by["Gone"].plex_removed_at = utcnow()
    used = svc.get_current_subscription(db_session, by["Usedup"].id)
    used.balance, used.status, used.expiry_at = 0, SubscriptionStatus.expired, utcnow()
    db_session.commit()
    return by


def test_to_everybody(client, db_session, login_as, boss, people, plex, told):  # noqa: F811
    login_as(client, boss.id)
    ids = [u.id for u in people.values()]
    before = {n: sub_of(db_session, u) and sub_of(db_session, u).expiry_at for n, u in people.items()}
    paid = len(db_session.exec(select(Renewal)).all())
    page = give(client, ids, confirm=False, days="7", hours="3", credit="2,50", reason="Server  down", tell="true")
    assert page.status_code == 200 and "People: 3" in page.text and "Skipped: 5" in page.text
    for why in ("no subscription", "no longer on Plex", "already finished", "nothing to add on this plan"):
        assert why in page.text
    assert sub_of(db_session, people["Monthly"]).expiry_at == before["Monthly"]  # only a preview
    done = client.post("/gift", data={**hidden(page.text), "ids": ids, "step": "send"})
    assert "People: 3" in done.text
    assert sub_of(db_session, people["Monthly"]).expiry_at == before["Monthly"] + timedelta(days=7)
    hourly = sub_of(db_session, people["Hourly"])
    assert hourly.balance == 23 * H and hourly.expiry_at == before["Hourly"] + timedelta(days=7)
    credit = sub_of(db_session, people["Credit"])
    assert credit.balance == 1250 * H and credit.expiry_at is None
    for name in ("Friend", "Ended", "Usedup", "Gone"):
        assert sub_of(db_session, people[name]).expiry_at == before[name], name
    assert len(db_session.exec(select(Renewal)).all()) == paid  # not income
    assert len(told) == 3 and all("Server down" in text for _to, _s, text in told)
    rows = db_session.exec(select(AuditLog).where(AuditLog.action == "gift")).all()
    assert len(rows) == 3
    assert "+7 days + 3 h · Server down" in client.get(
        f"/users/{people['Hourly'].id}/subscription").text
    # The page of the message, from the notifications log.
    for log in db_session.exec(select(NotificationLog).where(NotificationLog.type == "gift")).all():
        shown = notification_preview.build_preview(db_session, log)
        assert shown.available and "Server down" in shown.html


def test_once_however_many_clicks(client, db_session, login_as, boss, people, plex, told):  # noqa: F811
    login_as(client, boss.id)
    ann = people["Monthly"]
    end = sub_of(db_session, ann).expiry_at
    page = give(client, [ann.id], confirm=False, days="7")
    form = {**hidden(page.text), "ids": ann.id, "step": "send"}
    client.post("/gift", data=form)
    assert "second time" in client.post("/gift", data=form).text
    # An older page, still open in another tab.
    stale = client.post("/gift", data={**form, "token": "another"})
    assert "Something changed" in stale.text
    assert sub_of(db_session, ann).expiry_at == end + timedelta(days=7)
    assert not told  # not ticked


def test_the_minutes_going_by_do_not_stop_the_confirmation(client, db_session, login_as, boss, people, plex):  # noqa: F811
    login_as(client, boss.id)
    page = give(client, [people["Hourly"].id], confirm=False, hours="1")
    sub = sub_of(db_session, people["Hourly"])
    sub.balance -= 120
    db_session.commit()
    client.post("/gift", data={**hidden(page.text), "ids": people["Hourly"].id, "step": "send"})
    assert sub_of(db_session, people["Hourly"]).balance == 21 * H - 120


def test_who_had_finished_comes_back(client, db_session, login_as, boss, people, plex):  # noqa: F811
    login_as(client, boss.id)
    ended, used = people["Ended"], people["Usedup"]
    assert "gets access back" in give(client, [ended.id], confirm=False, days="5", also_ended="true").text
    give(client, [ended.id], days="5", also_ended="true")
    sub = sub_of(db_session, ended)
    assert local_date(sub.expiry_at) == local_date(utcnow()) + timedelta(days=5)
    assert sub.status == SubscriptionStatus.active and not db_session.get(AppUser, ended.id).access_suspended
    assert plex.shared == [ended.plex_email]
    # Days alone don't help who has no hours left.
    assert "not enough" in give(client, [used.id], confirm=False, days="5", also_ended="true").text
    give(client, [used.id], hours="2", also_ended="true")
    assert sub_of(db_session, used).balance == 2 * H
    assert sub_of(db_session, used).status == SubscriptionStatus.active


def test_plex_silent_the_time_is_there_anyway(client, db_session, login_as, boss, people, plex, monkeypatch):  # noqa: F811
    def down(*a, **k):
        raise RuntimeError("down")
    monkeypatch.setattr(plex_service, "share", down)
    login_as(client, boss.id)
    page = give(client, [people["Ended"].id], days="5", also_ended="true")
    assert "Plex did not respond" in page.text and "Ended" in page.text
    assert sub_of(db_session, people["Ended"]).status == SubscriptionStatus.active


def test_suspended_by_hand_stays_suspended(client, db_session, login_as, boss, people, plex):  # noqa: F811
    ann = people["Monthly"]
    ann.access_suspended = True
    db_session.commit()
    login_as(client, boss.id)
    give(client, [ann.id], days="5", also_ended="true")
    assert not plex.shared and db_session.get(AppUser, ann.id).access_suspended


def test_wont_renew_is_not_forgotten(client, db_session, login_as, boss, people, plex):  # noqa: F811
    ann = people["Monthly"]
    svc.set_wont_renew(db_session, sub_of(db_session, ann), True)
    login_as(client, boss.id)
    give(client, [ann.id], days="5")
    assert sub_of(db_session, ann).wont_renew


@pytest.mark.parametrize("form", [
    {}, {"days": "0"}, {"days": "-1"}, {"days": "366"}, {"days": "x"}, {"hours": "1001"}, {"credit": "nan"},
    {"credit": "-1"}, {"credit": "inf"}, {"days": "1e3"},
])
def test_odd_amounts(client, db_session, login_as, boss, people, plex, form):  # noqa: F811
    login_as(client, boss.id)
    resp = client.post("/gift", data={"ids": people["Monthly"].id, "step": "send", "token": "x", **form})
    assert resp.status_code == 400
    assert db_session.exec(select(AuditLog).where(AuditLog.action == "gift")).first() is None


def test_who_may(client, db_session, login_as, boss, people, plex):  # noqa: F811
    ann = people["Monthly"]
    end = sub_of(db_session, ann).expiry_at
    mod = AppUser(real_name="Mod", role=Role.moderator)
    admin = AppUser(real_name="Adm", role=Role.admin)
    db_session.add_all([mod, admin])
    db_session.commit()
    ann.manager_id = mod.id
    db_session.commit()
    for who in (mod, ann):
        login_as(client, who.id)
        assert client.get(f"/gift?ids={ann.id}").status_code == 403
        assert client.post("/gift", data={"ids": ann.id, "days": "7", "step": "send", "token": "x"}).status_code == 403
        assert 'id="bulkGift"' not in client.get("/users").text
    login_as(client, admin.id)
    assert "Choose the people" in client.get(f"/gift?ids={boss.id}").text
    assert client.get("/gift").status_code == 200
    assert 'id="bulkGift"' in client.get("/users").text
    assert "/gift?ids=" in client.get(f"/users/{ann.id}/subscription").text
    give(client, [ann.id, boss.id, 99999], days="7")
    assert sub_of(db_session, ann).expiry_at == end + timedelta(days=7)


def test_messages_in_every_language(db_session, boss, people):  # noqa: F811
    from app.services import notifications, push_texts
    from app.services.notification_templates import render_email, render_telegram
    ann = people["Hourly"]
    sub = sub_of(db_session, ann)
    detail = {"days": 1, "hours": 2, "reason": "a <b> & *c*", "until": "2027-03-01", "balance": 5 * H}
    for lang in ("it", "en", "fr", "de", "es", "pt"):
        ann.locale = lang
        ctx = notifications._gift_ctx(db_session, ann, db_session.get(Plan, sub.plan_id), sub, detail)
        subject, html, text = render_email(db_session, "user_gift", lang, ctx, unsubscribe_url="")
        assert "2" in subject and "&lt;b&gt;" in html and "5" in text, lang
        assert "\\*c\\*" in render_telegram(db_session, "user_gift", lang, ctx)
        assert push_texts.payload("user_gift", lang, ctx)["body"]
        bare = {**ctx, "reason": "", "expiry_date": "", "left": ""}
        assert "None" not in render_telegram(db_session, "user_gift", lang, bare)


def test_api(client, db_session, boss, people, plex, told, keys):  # noqa: F811
    ann, hourly, credit = people["Monthly"], people["Hourly"], people["Credit"]
    end = sub_of(db_session, ann).expiry_at
    url = f"/users/{ann.id}/gift"
    assert _error(_send(client, keys["ro"], "POST", url, {"days": 7}, idem="a"))
    assert _send(client, keys["rw"], "POST", url, {"days": 7}).status_code == 422
    for _ in range(2):
        got = _send(client, keys["rw"], "POST", url, {"days": 7, "reason": "Sorry", "notify": True}, idem="g1")
        assert got.status_code == 200, got.text
    assert sub_of(db_session, ann).expiry_at == end + timedelta(days=7) and len(told) == 1
    for who, body, code in ((ann, {}, 422), (ann, {"days": 1, "hours": 1}, 422), (ann, {"hours": 1}, 409),
                            (people["Nobody"], {"days": 1}, 409), (people["Gone"], {"days": 1}, 409)):
        assert _send(client, keys["rw"], "POST", f"/users/{who.id}/gift", body, idem=f"{who.id}{body}").status_code == code
    # What is left, and the price per hour.
    assert _send(client, keys["rw"], "PUT", f"/users/{hourly.id}/left", {"minutes": 90}).json()["minutes_left"] == 90
    assert _send(client, keys["rw"], "PUT", f"/users/{hourly.id}/left", {"credit_cents": 90}).status_code == 422
    assert _send(client, keys["rw"], "PUT", f"/users/{ann.id}/left", {"minutes": 90}).status_code == 409
    got = _send(client, keys["rw"], "PUT", f"/users/{credit.id}/left", {"credit_cents": 500}).json()
    assert got["credit_left_cents"] == 500 and got["minutes_left"] == 20 * 60
    got = _send(client, keys["rw"], "PUT", f"/users/{credit.id}/price-per-hour", {"price_per_hour_cents": 50}).json()
    assert got["price_per_hour_cents"] == 50 and got["minutes_left"] == 10 * 60
    _send(client, keys["rw"], "PUT", f"/users/{credit.id}/price-per-hour", {"price_per_hour_cents": None})
    assert _send(client, keys["rw"], "PUT", f"/users/{ann.id}/price-per-hour", {"price_per_hour_cents": 5}).status_code == 409
    plans = {p["name"]: p for p in _send(client, keys["ro"], "GET", "/plans").json()["items"]}
    assert plans["20 hours"]["hours"] == 20 and plans["Credit"]["price_per_hour_cents"] == 25


def test_only_the_part_that_counts():
    sub = Subscription(user_id=1, plan_id=1, expiry_at=None, balance=5)
    plan = Plan(slug="x", name="x", is_paid=True, rate_cents=10)
    assert gifts.Gift(1, 2, 3).part_for(plan, sub) == gifts.Gift(0, 0, 3)
    assert not gifts.Gift() and gifts.text(gifts.Gift(1, 2, 0), "en") == "1 day + 2 h"
    assert meter.counted(plan, sub)

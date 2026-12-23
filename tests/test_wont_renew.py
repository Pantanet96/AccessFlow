"""Who won't renew: nothing to ask or collect, access until the expiry, then off
the server when an admin says so. And the prices in the end-of-trial messages."""
from datetime import timedelta

import pytest
from sqlmodel import select

import app.services.mail_service as mail_service
import app.services.plex_service as plex_service
from app.models import (
    AppUser, AuditLog, Plan, Renewal, Role, Subscription, SubscriptionStatus, utcnow,
)
from app.services import access_service, notifications as notif, removals, reports
from app.services import subscriptions as sub_svc
from app.services.worklist import build_worklist


@pytest.fixture
def plex(monkeypatch):
    calls = {"removed": [], "unshared": [], "shared": []}
    monkeypatch.setattr(plex_service, "remove_friend", calls["removed"].append)
    monkeypatch.setattr(plex_service, "unshare", calls["unshared"].append)
    monkeypatch.setattr(plex_service, "share", lambda e, s: calls["shared"].append(e))
    return calls


@pytest.fixture
def mails(monkeypatch):
    sent = []
    monkeypatch.setattr(mail_service, "send_email",
                        lambda to, subj, body, html=None, **kw: sent.append((to, subj, body)) or True)
    return sent


@pytest.fixture
def boss(db_session):
    u = AppUser(role=Role.admin, real_name="Boss")
    db_session.add(u)
    db_session.commit()
    return u


def _plan(session, slug="bronze"):
    return session.exec(select(Plan).where(Plan.slug == slug)).one()


def _person(session, name, left, *, plan="bronze", manager=None, **kw):
    u = AppUser(role=Role.user, real_name=name, plex_email=f"{name.lower()}@ex.com",
                manager_id=manager and manager.id, **kw)
    session.add(u)
    session.commit()
    s = Subscription(
        user_id=u.id, plan_id=_plan(session, plan).id, start_at=utcnow() - timedelta(days=60),
        expiry_at=utcnow() + timedelta(days=left),
        status=SubscriptionStatus.expired if left < 0 else SubscriptionStatus.active)
    session.add(s)
    session.commit()
    return u, s


def _names(rows):
    return [r["user"].real_name for r in rows]


def test_nothing_to_ask_or_collect(client, db_session, boss, login_as, plex, mails):
    ada, sub = _person(db_session, "Ada", 3, manager=boss)
    db_session.add(Renewal(subscription_id=sub.id, plan_id=sub.plan_id))
    db_session.commit()
    login_as(client, boss.id)
    r = client.post(f"/subscriptions/{sub.id}/wont-renew", data={"next": "/requests"},
                    follow_redirects=False)
    assert r.headers["location"] == "/requests"
    db_session.expire_all()
    assert sub.wont_renew and not sub_svc.has_pending_renewal(db_session, sub.id)
    assert notif.collectables(db_session, lookahead=30) == []
    assert build_worklist(db_session, boss)["to_collect"] == []
    notif.run_expiry_scan(db_session)
    assert mails == []
    # Still in until the expiry.
    assert access_service.reconcile_all(db_session) == 0 and removals.all_due(db_session) == []
    page = client.get(f"/users/{ada.id}/subscription").text
    assert 'name="value" value="0"' in page and f"/subscriptions/{sub.id}/remind" not in page
    assert db_session.exec(select(AuditLog.action)).all()[-1] == "wont_renew"


def test_no_grace_and_due_the_day_after(db_session, plex):
    _person(db_session, "Grace", -1, grace_days=10)
    _, sub = _person(db_session, "Quit", -1, grace_days=10)
    sub.wont_renew = True
    db_session.commit()
    assert access_service.reconcile_all(db_session) == 1
    assert plex["unshared"] == ["quit@ex.com"]
    assert _names(removals.all_due(db_session)) == ["Quit"]


def test_silent_paid_people_are_due_after_a_while(db_session, boss):
    _person(db_session, "Recent", -14)
    _person(db_session, "Silent", -20)
    _person(db_session, "Friend", -20, plan="family_friends")
    db_session.exec(select(Subscription)).all()[-1].expiry_at = None
    db_session.commit()
    work = build_worklist(db_session, boss)
    assert _names(work["to_remove"]) == ["Silent"]
    assert _names(work["to_collect"]) == ["Recent"]  # each one in a single place


def test_old_customers_do_not_flood_the_staff(db_session, boss, mails):
    boss.notify_email = "boss@ex.com"
    _person(db_session, "Ancient", -300)
    _person(db_session, "Silent", -16)
    notif.run_removal_reminders(db_session)
    assert [s for _, s, _ in mails] == ["Da togliere dal server: Silent"]


@pytest.mark.parametrize("again", ["undo", "renew", "plan", "date"])
def test_changed_their_mind(client, db_session, boss, login_as, again):
    ada, sub = _person(db_session, "Ada", 3)
    sub_svc.set_wont_renew(db_session, sub, True)
    login_as(client, boss.id)
    if again == "undo":
        client.post(f"/subscriptions/{sub.id}/wont-renew", data={"value": "0"})
    elif again == "renew":
        client.post(f"/subscriptions/{sub.id}/renew", data={"periods": "1"})
    elif again == "plan":
        client.post(f"/users/{ada.id}/subscription/plan", data={"plan_slug": "bronze"})
    else:
        day = (utcnow() + timedelta(days=40)).date().isoformat()
        client.post(f"/users/{ada.id}/subscription/expiry", data={"expiry_date": day})
    db_session.expire_all()
    assert sub.wont_renew is False


def test_only_who_manages_them(client, db_session, login_as):
    ada, sub = _person(db_session, "Ada", 3)
    other = AppUser(role=Role.moderator, real_name="Other")
    db_session.add(other)
    db_session.commit()
    for who in (ada, other):
        login_as(client, who.id)
        assert client.post(f"/subscriptions/{sub.id}/wont-renew").status_code == 403
        assert client.post("/users/remove-from-server", data={"ids": ada.id}).status_code == 403


def test_remove_the_ticked_ones_and_come_back(client, db_session, boss, login_as, plex):
    (a, sa), (b, _), (c, sc) = [_person(db_session, n, -20) for n in ("Ann", "Ben", "Cid")]
    login_as(client, boss.id)
    assert client.get("/").text.count('name="ids"') == 3
    # Cid paid after the page was opened.
    sc.expiry_at, sc.status = utcnow() + timedelta(days=30), SubscriptionStatus.active
    db_session.commit()
    r = client.post("/users/remove-from-server", data={"ids": [a.id, c.id]},
                    follow_redirects=False)
    assert r.headers["location"] == "/?removed=1&left=0" and plex["removed"] == ["ann@ex.com"]
    db_session.expire_all()
    assert _names(removals.all_due(db_session)) == ["Ben"]
    assert db_session.get(AppUser, a.id).is_active  # page and history stay
    # Not Ann (removed) nor Ben (to remove): only who is a customer again.
    assert [r["user_name"] for r in notif.collectables(db_session, lookahead=30)] == ["Cid"]
    # Back: a renewal, paid, and the libraries are shared again.
    client.post(f"/subscriptions/{sa.id}/renew", data={"periods": "1"})
    ren = sub_svc.get_pending_renewal(db_session, sa.id)
    client.post(f"/renewals/{ren.id}/pay", data={"causale": "cash"})
    db_session.expire_all()
    assert a.plex_removed_at is None and not a.access_suspended and plex["shared"] == ["ann@ex.com"]


def test_plex_down_changes_nothing(client, db_session, boss, login_as, monkeypatch):
    calls = []

    def down(email):
        calls.append(email)
        raise OSError("plex.tv")

    monkeypatch.setattr(plex_service, "remove_friend", down)
    people = [_person(db_session, n, -20)[0] for n in ("Ann", "Ben", "Cid")]
    login_as(client, boss.id)
    r = client.post("/users/remove-from-server", data={"ids": [p.id for p in people]},
                    follow_redirects=False)
    assert r.headers["location"] == "/?removed=0&left=3" and len(calls) == 2
    r = client.post(f"/users/{people[0].id}/remove-plex", follow_redirects=False)
    assert "remove_failed=1" in r.headers["location"]
    db_session.expire_all()
    assert all(p.plex_removed_at is None for p in people)
    assert len(removals.all_due(db_session)) == 3


def test_already_off_plex_counts_as_removed(monkeypatch):
    from plexapi.exceptions import NotFound

    class Account:
        def removeFriend(self, email):
            raise NotFound("no such user")

    monkeypatch.setattr(plex_service, "_account", Account)
    plex_service.remove_friend("gone@ex.com")


def test_reports_do_not_expect_their_money(db_session):
    now = utcnow().replace(day=10)
    _, sub = _person(db_session, "Ada", 0)
    sub.expiry_at = now.replace(day=20)
    db_session.commit()
    due = reports.earnings(db_session, ref=now)["current_collectable"]
    sub_svc.set_wont_renew(db_session, sub, True)
    after = reports.earnings(db_session, ref=now)["current_collectable"]
    assert due > 0 and after == 0


# ---- end-of-trial messages ----

def test_trial_messages_with_the_chosen_prices(db_session, mails):
    plan = _plan(db_session)
    plan.name, plan.price_cents, plan.offer_after_trial = "Base", 500, True
    _, sub = _person(db_session, "Ada", 3, plan="trial")
    notif.notify_expiry(db_session, sub, 3)
    notif.notify_expiry(db_session, sub, -2)
    _, paid = _person(db_session, "Bea", 3)
    notif.notify_expiry(db_session, paid, 3)
    (_, before, text), (_, over, text2), (_, other, text3) = mails
    assert before == "La tua prova finisce tra 3 giorni" and over == "La tua prova è finita"
    assert "Base (1 mese): 5,00 €" in text and "Base (1 mese): 5,00 €" in text2
    assert "Il tuo abbonamento" in other and "5,00" not in text3
    plan.offer_after_trial = False
    db_session.commit()
    mails.clear()
    notif.notify_expiry_manual(db_session, sub)
    assert "prezzi" not in mails[0][2]


def test_only_paid_plans_can_be_offered(client, db_session, login_as):
    boss = AppUser(role=Role.superadmin, real_name="Root")
    db_session.add(boss)
    db_session.commit()
    login_as(client, boss.id)
    for slug, wanted in (("bronze", True), ("trial", False)):
        p = _plan(db_session, slug)
        client.post(f"/plans/{p.id}/edit", data={
            "name": p.name, "price": "5", "duration_months": "1", "active": "on",
            "offer_after_trial": "true"})
        db_session.expire_all()
        assert p.offer_after_trial is wanted

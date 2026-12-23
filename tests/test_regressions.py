"""Bugs found by reading the code (1.9.4), one test each."""
from datetime import date, datetime, timedelta

import httpx
import pytest
from sqlmodel import select

import app.services.mail_service as mail_service
import app.services.plex_service as plex_service
from app import scheduler
from app.config import get_settings
from app.models import (
    AppUser, AuditLog, NotificationLog, NotificationType, Plan, Role, Subscription,
    SubscriptionStatus, local_date, local_noon, utcnow,
)
from app.services import access_service, notifications as notif, plex_oauth, push_texts, reports
from app.services import notification_templates as nt
from app.services import settings_store, subscriptions as sub_svc
from app.services.worklist import build_worklist

DAY = date(2026, 6, 10)


def _plan(session, slug="bronze"):
    return session.exec(select(Plan).where(Plan.slug == slug)).one()


def _user(session, name, role=Role.user, **kw):
    u = AppUser(role=role, real_name=name, plex_email=f"{name.lower()}@ex.com", **kw)
    session.add(u)
    session.commit()
    session.refresh(u)
    return u


def _sub(session, user, expiry, plan="bronze", status=SubscriptionStatus.active):
    s = Subscription(user_id=user.id, plan_id=_plan(session, plan).id,
                     start_at=expiry - timedelta(days=30), expiry_at=expiry, status=status)
    session.add(s)
    session.commit()
    session.refresh(s)
    return s


@pytest.fixture
def admin(db_session):
    return db_session.exec(select(AppUser).where(AppUser.role == Role.superadmin)).one()


@pytest.fixture
def mails(monkeypatch):
    sent = []
    monkeypatch.setattr(mail_service, "send_email",
                        lambda to, subj, body, html=None, **kw: sent.append((to, subj, body)) or True)
    return sent


@pytest.fixture
def plex(monkeypatch):
    """A Plex that can be switched off."""
    class State:
        down = False
        calls = []

    state = State()
    state.calls = []

    def call(email, *a):
        if state.down:
            raise ConnectionError("plex.tv")
        state.calls.append(email)

    monkeypatch.setattr(plex_service, "share", call)
    monkeypatch.setattr(plex_service, "unshare", call)
    return state


# ---- Collect: people without a manager ----

def test_collect_lists_people_without_a_manager(client, db_session, login_as, admin):
    mod = _user(db_session, "Mod", Role.moderator)
    _sub(db_session, _user(db_session, "Mine"), utcnow() + timedelta(days=2))
    _sub(db_session, _user(db_session, "Theirs", manager_id=mod.id), utcnow() + timedelta(days=2))
    login_as(client, admin.id)
    page = client.get("/requests").text
    assert "Mine" in page and "Theirs" in page
    login_as(client, mod.id)
    page = client.get("/requests").text
    assert "Mine" not in page and "Theirs" in page


def test_superadmin_digest_is_about_people_without_a_manager(db_session, mails, admin):
    now = utcnow()
    mod = _user(db_session, "Mod", Role.moderator, digest_enabled=False)
    admin.notify_email, admin.digest_weekday = "boss@ex.com", local_date(now).weekday()
    db_session.add(admin)
    _sub(db_session, _user(db_session, "Mine"), now + timedelta(days=2))
    _sub(db_session, _user(db_session, "Theirs", manager_id=mod.id), now + timedelta(days=2))
    assert notif.run_manager_digests(db_session, today=now) == 1
    (to, _subj, body), = mails
    assert to == "boss@ex.com" and "Mine" in body and "Theirs" not in body


# ---- The expiry day is a day of access, whatever the hour ----

@pytest.mark.parametrize("hour", [0, 5, 20])
@pytest.mark.parametrize("grace", [0, 3])
def test_access_lasts_through_the_last_day(db_session, plex, hour, grace):
    u = _user(db_session, "Day", grace_days=grace)
    _sub(db_session, u, datetime(2026, 6, 10, hour, 30))
    last = datetime(2026, 6, 10 + grace, 7)
    assert access_service.reconcile_all(db_session, now=last) == 0
    assert access_service.reconcile_all(db_session, now=last + timedelta(days=1)) == 1


@pytest.mark.parametrize("locale", ["it", "en", "fr", "de", "es", "pt"])
def test_messages_on_the_expiry_day_do_not_say_suspended(db_session, locale):
    u = _user(db_session, "Day", locale=locale)
    today, tomorrow = (
        notif._expiry_ctx(db_session, u, _plan(db_session), DAY.isoformat(), d) for d in (0, -1))
    assert not today["suspended"] and tomorrow["suspended"]
    gone = nt.render_email(db_session, "user_overdue", locale, tomorrow)
    for text, other in zip(nt.render_email(db_session, "user_overdue", locale, today), gone):
        assert text and text != other
    tg = nt.render_telegram(db_session, "user_overdue", locale, today)
    assert tg.startswith("⏳")
    assert nt.render_telegram(db_session, "user_overdue", locale, tomorrow).startswith("🚫")
    assert push_texts.payload("user_overdue", locale, today)["body"]


def test_grace_left_counts_the_days_of_access(db_session):
    u = _user(db_session, "Grace", grace_days=3)
    ctx = [notif._expiry_ctx(db_session, u, _plan(db_session), DAY.isoformat(), d)
           for d in (-1, -3, -4)]
    assert [(c["grace_left"], c["suspended"]) for c in ctx] == [(3, False), (1, False), (0, True)]


# ---- Typed dates are days, in any timezone ----

@pytest.mark.parametrize("tz", ["Europe/Rome", "America/Los_Angeles", "Pacific/Auckland"])
def test_typed_dates_keep_their_day(client, db_session, login_as, admin, monkeypatch, tz):
    monkeypatch.setattr(get_settings(), "tz", tz)
    u = _user(db_session, "Typed")
    login_as(client, admin.id)
    client.post(f"/users/{u.id}/subscription/plan",
                data={"plan_slug": "bronze", "start_date": "2026-03-01", "periods": "1"})
    sub = db_session.exec(select(Subscription).where(Subscription.user_id == u.id)).one()
    assert local_date(sub.start_at) == date(2026, 3, 1)
    assert local_date(sub.expiry_at) == date(2026, 4, 1)
    client.post(f"/users/{u.id}/subscription/expiry", data={"expiry_date": "2026-06-10"})
    db_session.refresh(sub)
    assert local_date(sub.expiry_at) == DAY


def test_a_month_is_a_month_on_the_wall_clock(db_session):
    # Paid at 00:30 on 1 March in Rome, still 28 February in UTC.
    assert get_settings().tz == "Europe/Rome"
    paid = datetime(2026, 2, 28, 23, 30)
    assert local_date(sub_svc.compute_expiry(paid, _plan(db_session))) == date(2026, 4, 1)


@pytest.mark.parametrize("typed", ["0002-06-10", "9999-12-31", "x"])
def test_impossible_dates_are_refused(client, db_session, login_as, admin, typed):
    login_as(client, admin.id)
    u = _user(db_session, "Typo")
    sub = _sub(db_session, u, utcnow())
    before = sub.expiry_at
    r = client.post(f"/users/{u.id}/subscription/expiry", data={"expiry_date": typed})
    db_session.refresh(sub)
    assert r.status_code == 400 and sub.expiry_at == before


# ---- Giving access back while Plex is down ----

def test_failed_reactivation_stays_visible(client, db_session, login_as, admin, plex):
    u = _user(db_session, "Back", access_suspended=True, plex_removed_at=utcnow())
    sub = _sub(db_session, u, utcnow() - timedelta(days=2), status=SubscriptionStatus.expired)
    renewal = sub_svc.create_renewal(db_session, sub, actor_id=admin.id, collected_by=None)
    login_as(client, admin.id)
    plex.down = True
    page = client.post(f"/renewals/{renewal.id}/pay", data={"causale": "cash"})
    db_session.expire_all()
    assert "reactivate_failed=1" in str(page.url) and 'role="alert"' in page.text
    assert u.access_suspended and u.plex_removed_at is not None
    assert [x["user"].id for x in build_worklist(db_session, admin)["paid_suspended"]] == [u.id]

    plex.down = False
    page = client.post(f"/users/{u.id}/reactivate")
    db_session.expire_all()
    assert "reactivate_failed" not in str(page.url)
    assert not u.access_suspended and u.plex_removed_at is None and plex.calls == [u.plex_email]


# ---- A short retention must not send reminders again ----

def _run_days(session, start, days):
    for n in range(days):
        now = start + timedelta(days=n)
        notif.run_expiry_scan(session, today=now)
        notif.run_removal_reminders(session, today=now)
        # Rows are stamped with the real clock: move them to the simulated day.
        for row in session.exec(select(NotificationLog)).all():
            if row.sent_at < utcnow() + timedelta(days=1):
                row.sent_at = now
                session.add(row)
        session.commit()
        notif.prune_old_notifications(session, today=now)


def test_short_retention_does_not_repeat_reminders(db_session, mails):
    settings_store.set_value(db_session, "notification_retention_days", "1")
    start = utcnow() + timedelta(days=5)  # after the real clock: see _run_days
    _sub(db_session, _user(db_session, "Often"), start + timedelta(days=7))
    _run_days(db_session, start, 12)
    assert len([m for m in mails if m[0] == "often@ex.com"]) == 5  # 7/3/1 before, 0, 3 after


def test_removal_reminder_is_sent_once(db_session, mails, admin):
    admin.notify_email = "boss@ex.com"
    db_session.add(admin)
    start = utcnow() + timedelta(days=5)
    _sub(db_session, _user(db_session, "Lapsed"), start - timedelta(days=15), plan="trial",
         status=SubscriptionStatus.expired)
    _run_days(db_session, start, 70)
    assert len([m for m in mails if m[0] == "boss@ex.com"]) == 1
    assert db_session.exec(select(NotificationLog).where(
        NotificationLog.type == NotificationType.trial_removal)).one()


# ---- The rest ----

def test_trial_without_any_days_gets_a_week(db_session):
    base = datetime(2026, 6, 1, 12)
    trial = _plan(db_session, "trial")
    assert trial.duration_days is None
    assert sub_svc.compute_expiry(base, trial) == base + timedelta(days=7)


def test_upcoming_expiries_include_today(db_session):
    noon = local_noon(DAY)
    _sub(db_session, _user(db_session, "Today"), noon - timedelta(hours=5))
    assert [r["user"] for r in reports.upcoming_expiries(db_session, ref=noon)] == ["Today"]


def _refuse(*a, **k):
    raise httpx.ConnectError("plex.tv is down")


@pytest.mark.parametrize("start,callback", [
    ("/login/plex", "/login/plex/callback"),
    ("/settings/plex/connect", "/settings/plex/callback"),
])
def test_plex_down_at_sign_in_is_a_message(client, db_session, login_as, admin, monkeypatch,
                                           start, callback):
    login_as(client, admin.id)
    monkeypatch.setattr(plex_oauth, "create_pin", lambda: {"id": 1, "code": "x"})
    client.get(start, follow_redirects=False)  # the PIN cookie for the callback
    monkeypatch.setattr(plex_oauth, "create_pin", _refuse)
    monkeypatch.setattr(plex_oauth, "poll_pin", _refuse)
    for page in (start, callback):
        r = client.get(page, follow_redirects=False)
        assert r.status_code == 503 and "Plex" in r.text


def test_expired_pin_is_not_an_error(monkeypatch):
    monkeypatch.setattr(httpx, "get", lambda url, **k: httpx.Response(
        404, request=httpx.Request("GET", url)))
    assert plex_oauth.poll_pin(1) is None


def test_a_late_job_still_runs(db_session):
    s = scheduler.start_scheduler()
    try:
        assert all(j.misfire_grace_time >= 3600 for j in s.get_jobs())
    finally:
        scheduler.shutdown_scheduler()


def test_profile_ignores_a_blank_name_and_a_bad_address(client, db_session, login_as):
    u = _user(db_session, "Named", notify_email="ok@ex.com")
    login_as(client, u.id)
    client.post("/profile", data={"section": "account", "real_name": "   ", "locale": u.locale})
    client.post("/profile", data={"section": "notifiche", "notify_email": "not an address",
                                  "notify_via_email": "on", "notify_via_telegram": "on"})
    db_session.expire_all()
    assert (u.real_name, u.notify_email) == ("Named", "ok@ex.com")
    assert not db_session.exec(select(AuditLog).where(AuditLog.action == "update_profile")).all()


def test_the_site_does_not_describe_itself(client):
    for path in ("/docs", "/redoc", "/openapi.json", "/docs/oauth2-redirect"):
        assert client.get(path).status_code == 404

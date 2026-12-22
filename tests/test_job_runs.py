"""Outcome of background jobs: recorded, shown in Settings and on the home page."""
from datetime import timedelta

import pytest
from sqlmodel import select

import app.scheduler as sched
from app.models import AppUser, Role, Subscription, SubscriptionStatus, utcnow
from app.services import job_runs, plex_service


@pytest.fixture(autouse=True)
def _clean():
    job_runs._unsaved.clear()
    yield
    job_runs._unsaved.clear()


def _run(monkeypatch, fn, job_id="db_backup"):
    monkeypatch.setitem(sched.job_by_id(job_id), "fn", fn)
    assert sched.run_job_now(job_id) is True


def _boom():
    raise OSError("disk full")


def _admin(session):
    return session.exec(select(AppUser).where(AppUser.role == Role.superadmin)).first()


def test_success_then_failure_then_success(db_session, monkeypatch):
    assert job_runs.last_run(db_session, "db_backup") is None
    _run(monkeypatch, lambda: None)
    assert job_runs.last_run(db_session, "db_backup")["status"] == "ok"
    _run(monkeypatch, _boom)
    db_session.expire_all()
    run = job_runs.last_run(db_session, "db_backup")
    assert run["status"] == "failed"
    assert run["problems"][0]["details"] == ["OSError: disk full"]
    assert len(sched.job_alerts(db_session)) == 1
    _run(monkeypatch, lambda: None)
    db_session.expire_all()
    assert sched.job_alerts(db_session) == []


def test_outcome_survives_a_database_that_refuses_writes(db_session, monkeypatch):
    def refuse(*a):
        raise OSError("disk full")

    monkeypatch.setattr(job_runs.settings_store, "set_value", refuse)
    _run(monkeypatch, _boom)
    assert job_runs.last_run(db_session, "db_backup")["status"] == "failed"


def test_plex_not_connected_is_skipped_not_an_alert(db_session, monkeypatch):
    def off(session):
        raise plex_service.PlexNotConnected("no token")

    monkeypatch.setattr("app.services.plex_import.import_plex_users", off)
    sched.run_job_now("plex_auto_import")
    assert job_runs.last_run(db_session, "plex_auto_import")["status"] == "skipped"
    assert sched.job_alerts(db_session) == []


def test_failed_stage_is_recorded_and_the_others_still_run(db_session, monkeypatch):
    def down(session):
        raise RuntimeError("scan broke")

    ran = []
    monkeypatch.setattr("app.services.notifications.run_expiry_scan", down)
    monkeypatch.setattr("app.services.notifications.prune_old_notifications",
                        lambda s: ran.append(1))
    sched.run_job_now("expiry_scan")
    run = job_runs.last_run(db_session, "expiry_scan")
    assert run["status"] == "failed"
    assert [p["kind"] for p in run["problems"]] == ["expiry_scan"]
    assert ran == [1]


def test_suspension_refused_by_plex_is_not_a_clean_run(db_session, monkeypatch):
    def down(*a, **k):
        raise RuntimeError("plex down")

    monkeypatch.setattr(plex_service, "unshare", down)
    user = AppUser(role=Role.user, real_name="Late Payer", plex_email="late@example.com",
                   notify_via_email=False)
    db_session.add(user)
    db_session.commit()
    db_session.add(Subscription(user_id=user.id, plan_id=1,
                                expiry_at=utcnow() - timedelta(days=60),
                                status=SubscriptionStatus.active))
    db_session.commit()
    sched.run_job_now("expiry_scan")
    run = job_runs.last_run(db_session, "expiry_scan")
    assert run["status"] == "partial"
    problem = next(p for p in run["problems"] if p["kind"] == "suspend_failed")
    assert problem["details"] == ["Late Payer"]


def test_report_outside_a_job_does_nothing():
    job_runs.report("send_failed", "x")
    assert job_runs._problems.get() is None


@pytest.mark.parametrize("text", [
    "https://api.telegram.org/bot123:SECRET-x/send", "GET /?X-Plex-Token=SECRET&a=1",
    "http://me:SECRET@host/", "password: SECRET",
])
def test_describe_hides_credentials(text):
    assert "SECRET" not in job_runs.describe(RuntimeError(text))


def test_every_stage_has_a_label():
    import inspect
    import re

    stages = re.findall(r'\("(\w+)", \w+\)', inspect.getsource(sched._run_expiry_scan))
    assert len(stages) == 7
    assert set(stages) <= set(job_runs.KINDS)


def test_shown_in_settings_and_home(client, db_session, login_as, monkeypatch):
    login_as(client, _admin(db_session).id)
    assert "Non ancora registrata" in client.get("/settings?group=jobs").text
    _run(monkeypatch, _boom)
    page = client.get("/settings?group=jobs").text
    assert "Fallita" in page and "OSError: disk full" in page
    home = client.get("/").text
    assert "Lavori automatici con problemi" in home and "OSError: disk full" in home


def test_home_alert_is_superadmin_only(client, db_session, login_as, monkeypatch):
    _run(monkeypatch, _boom)
    admin = AppUser(role=Role.admin, real_name="Admin Two")
    db_session.add(admin)
    db_session.commit()
    login_as(client, admin.id)
    assert "disk full" not in client.get("/").text

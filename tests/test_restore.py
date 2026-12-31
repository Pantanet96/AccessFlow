"""Restoring a backup from the app: checks, the swap, and going back on failure."""
import sqlite3
import threading
import time
from contextlib import closing

import pytest
from sqlmodel import Session, select

from app import maintenance, scheduler
from app.config import get_settings
from app.db import engine
from app.models import AppUser, AuditLog, Role
from app.security import hash_password
from app.services import backup, job_runs, restore, settings_store

PASSWORD = "Restore-Passw0rd-1"


@pytest.fixture(autouse=True)
def _clean(db_session):
    folder = backup._backups_dir()
    for f in folder.glob("*") if folder.exists() else ():
        f.unlink()
    restore.clean_staged(max_age=0)
    yield
    db_session.close()
    assert not list(restore._folder().glob("work-*"))  # nothing left behind, ever


@pytest.fixture
def boss(db_session):
    user = db_session.exec(select(AppUser).where(AppUser.role == Role.superadmin)).one()
    user.password_hash = hash_password(PASSWORD)
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)
    return user


def _names():
    with Session(engine) as s:
        return {u.real_name for u in s.exec(select(AppUser)).all()}


def _add(session, name):
    session.add(AppUser(role=Role.user, real_name=name))
    session.commit()


def _post(client, name, password=PASSWORD):
    return client.post(f"/settings/restore/{name}", data={"current_password": password},
                       follow_redirects=False)


def test_restore_from_the_list(client, db_session, login_as, boss):
    _add(db_session, "Before")
    settings_store.set_value(db_session, "smtp_host", "old.example.com")
    name = backup.backup_database().name
    _add(db_session, "After")
    settings_store.set_value(db_session, "smtp_host", "new.example.com")
    from app import runtime_config

    assert runtime_config.smtp_config()["host"] == "new.example.com"  # cached
    login_as(client, boss.id)
    assert f"/settings/restore/{name}" in client.get("/settings?group=sistema").text
    page = client.get(f"/settings/restore/{name}")
    assert page.status_code == 200 and "APP_SECRET_KEY" not in page.text
    db_session.close()

    r = _post(client, name)
    assert r.status_code == 303 and r.headers["location"] == "/login/local?restored=1"
    assert "Before" in _names() and "After" not in _names()
    assert runtime_config.smtp_config()["host"] == "old.example.com"
    # The database that was replaced is in the list, to go back.
    newest = backup.list_backups()[0]["name"]
    with closing(sqlite3.connect(backup.backup_path(newest))) as db:
        assert db.execute("SELECT 1 FROM app_user WHERE real_name='After'").fetchone()
    with Session(engine) as s:
        entry = s.exec(select(AuditLog).where(AuditLog.action == "restore_backup")).one()
        assert name in entry.detail and entry.actor_id == boss.id


def test_every_old_session_must_sign_in_again(client, db_session, login_as, boss):
    name = backup.backup_database().name
    from app.auth.session import COOKIE_NAME, make_token

    boss_id = boss.id
    # A cookie issued after the backup, with a higher counter than the backup has.
    boss.session_gen = 5
    db_session.add(boss)
    db_session.commit()
    cookie = make_token(boss_id, 5)
    client.cookies.set(COOKIE_NAME, cookie)
    db_session.close()
    assert _post(client, name).status_code == 303
    for old in (cookie, make_token(boss_id, 0)):
        client.cookies.set(COOKIE_NAME, old)
        assert client.get("/", follow_redirects=False).headers["location"] == "/login"


def test_upload_check_cancel_and_restore(client, db_session, login_as, boss):
    _add(db_session, "InTheFile")
    data = backup.backup_database().read_bytes()
    db_session.exec(AppUser.__table__.delete().where(AppUser.real_name == "InTheFile"))
    db_session.commit()
    login_as(client, boss.id)
    db_session.close()

    def upload():
        r = client.post("/settings/restore/upload", files={"file": ("../../x.db", data)},
                        follow_redirects=False)
        assert r.status_code == 303
        return r.headers["location"].rsplit("/", 1)[1]
    first = upload()
    assert "InTheFile" not in _names()  # nothing happens until the confirmation
    client.post(f"/settings/restore/{first}/cancel")
    assert client.get(f"/settings/restore/{first}").status_code == 404
    second = upload()
    assert _post(client, second).status_code == 303
    assert "InTheFile" in _names()
    assert list(restore._folder().iterdir()) == []


def _variant(tmp_path, *sql):
    path = tmp_path / "variant.db"
    path.write_bytes(backup.backup_database().read_bytes())
    with closing(sqlite3.connect(path)) as db:
        db.execute("PRAGMA journal_mode=DELETE")
        for q in sql:
            db.execute(q)
        db.commit()
    return path


@pytest.mark.parametrize("code,sql", [
    ("newer", ["UPDATE alembic_version SET version_num='ffffffffffff'"]),
    ("newer", ["UPDATE alembic_version SET version_num=substr(version_num,1,6)"]),
    ("no_admin", ["UPDATE app_user SET is_active=0 WHERE role='superadmin'"]),
    ("no_admin", ["UPDATE app_user SET password_hash=NULL"]),
    ("not_accessflow", ["DROP TABLE alembic_version"]),
    ("not_accessflow", ["DELETE FROM alembic_version"]),
    ("not_accessflow", ["CREATE TRIGGER t AFTER INSERT ON audit_log BEGIN "
                        "UPDATE app_user SET role='superadmin'; END"]),
])
def test_unusable_backups_are_refused(boss, tmp_path, code, sql):
    with pytest.raises(restore.RestoreError) as err:
        restore.inspect(_variant(tmp_path, *sql))
    assert err.value.code == code


def test_files_that_are_not_databases(client, db_session, login_as, boss, tmp_path):
    good = backup.backup_database().read_bytes()
    login_as(client, boss.id)
    before = _names()
    half = len(good) // 2
    for content in (b"", b"hello", good[:half], good[:half] + b"\xff" * 20000 + good[half + 20000:]):
        r = client.post("/settings/restore/upload", files={"file": ("a.db", content)})
        assert r.status_code == 400 and 'name="current_password"' not in r.text
    assert _names() == before and list(restore._folder().iterdir()) == []


def test_password_is_required_and_guesses_are_limited(client, db_session, login_as, boss):
    name = backup.backup_database().name
    _add(db_session, "Still here")
    login_as(client, boss.id)
    assert [_post(client, name, "wrong").status_code for _ in range(6)] == [400] * 5 + [429]
    assert _post(client, name).status_code == 429
    assert "Still here" in _names()


@pytest.mark.parametrize("role", [Role.admin, Role.moderator, Role.user])
def test_only_the_superadmin(client, db_session, login_as, boss, role):
    name = backup.backup_database().name
    user = AppUser(role=role, real_name="Nope", password_hash=hash_password(PASSWORD))
    db_session.add(user)
    db_session.commit()
    login_as(client, user.id)
    assert client.get(f"/settings/restore/{name}").status_code == 403
    assert _post(client, name).status_code == 403
    assert client.post("/settings/restore/upload",
                       files={"file": ("a.db", b"x")}).status_code == 403


@pytest.mark.parametrize("name", ["..%2Ftest.db", "test.db", "upload-*.db", "app-missing.db"])
def test_only_listed_files(client, login_as, boss, name):
    login_as(client, boss.id)
    assert client.get(f"/settings/restore/{name}").status_code == 404
    assert _post(client, name).status_code == 404


def test_backup_of_an_older_version_is_migrated(client, db_session, login_as, boss, tmp_path):
    path = _variant(tmp_path, "DROP TABLE appreciation",
                    "ALTER TABLE app_user DROP COLUMN last_viewed_at",
                    "ALTER TABLE app_user DROP COLUMN viewings_checked_at",
                    "ALTER TABLE app_user DROP COLUMN out_of_appreciation",
                    "DROP TABLE api_request", "DROP TABLE api_key",
                    "DROP TABLE push_device", "DROP TABLE user_note", "DROP TABLE temp_library",
                    "ALTER TABLE broadcast DROP COLUMN subject",
                    "ALTER TABLE subscription DROP COLUMN wont_renew",
                    "ALTER TABLE plan DROP COLUMN offer_after_trial",
                    *(f"ALTER TABLE plan DROP COLUMN {c}" for c in (
                        "hours", "rate_cents", "max_streams", "cut_sharing", "let_finish")),
                    *(f"ALTER TABLE subscription DROP COLUMN {c}" for c in (
                        "balance", "balance_full", "balance_step", "rate_cents", "finishing")),
                    "DROP TABLE user_label", "DROP TABLE label",
                    "UPDATE alembic_version SET version_num='b0c1d2e3f4a5'",
                    "UPDATE app_user SET real_name='From 1.8.9' WHERE role='superadmin'")
    assert restore.inspect(path)["older"] is True
    boss_id = boss.id
    db_session.close()
    restore.restore(path, actor_id=boss_id, label="old")
    assert "From 1.8.9" in _names()
    with closing(sqlite3.connect(get_settings().database_path)) as db:
        assert db.execute("SELECT count(*) FROM push_device").fetchone() == (0,)


def test_other_page_size(db_session, boss, tmp_path):
    path = _variant(tmp_path, "UPDATE app_user SET real_name='Pages' WHERE role='superadmin'")
    with closing(sqlite3.connect(path)) as db:
        db.execute("PRAGMA page_size=8192")
        db.execute("VACUUM")
    boss_id = boss.id
    db_session.close()
    restore.restore(path, actor_id=boss_id, label="pages")
    assert "Pages" in _names()


def test_other_secret_key_is_announced_and_survivable(client, db_session, login_as, boss,
                                                      tmp_path):
    from app.services.settings_store import _fernet_from

    settings_store.set_value(db_session, "smtp_host", "x")
    foreign = _fernet_from("another-key").encrypt(b"y").decode()
    path = _variant(tmp_path, f"UPDATE app_setting SET value='{foreign}'")
    info = restore.inspect(path)
    assert info["unreadable"] == info["secrets"] >= 1
    login_as(client, boss.id)
    r = client.post("/settings/restore/upload", files={"file": ("a.db", path.read_bytes())})
    assert "APP_SECRET_KEY" in r.text and 'name="current_password"' in r.text
    db_session.close()
    assert _post(client, str(r.url).rsplit("/", 1)[1]).status_code == 303
    login_as(client, boss.id)
    assert client.get("/login/local").status_code == 200


def test_failed_swap_puts_the_previous_database_back(client, db_session, login_as, boss,
                                                     monkeypatch):
    name = backup.backup_database().name
    _add(db_session, "Must survive")
    login_as(client, boss.id)
    db_session.close()
    real, calls = restore._verify_live, []

    def verify():
        calls.append(1)
        if len(calls) == 1:
            assert "Must survive" not in _names()  # the swap had really happened
            raise RuntimeError("disk trouble")
        real()
    monkeypatch.setattr(restore, "_verify_live", verify)
    r = _post(client, name)
    assert r.status_code == 409 and len(calls) == 2
    assert "Must survive" in _names()
    assert client.get("/settings?group=sistema").status_code == 200  # still signed in


def test_failed_migration_never_touches_the_live_database(db_session, boss, monkeypatch):
    path = backup.backup_database()

    def broken(_path):
        raise RuntimeError("bad migration")
    monkeypatch.setattr(restore, "run_migrations", broken)
    monkeypatch.setattr(restore, "_replace", lambda *a: pytest.fail("touched"))
    with pytest.raises(restore.RestoreError, match="failed"):
        restore.restore(path, actor_id=boss.id, label="x")


def test_waits_for_nothing_while_a_job_runs(db_session, boss, monkeypatch):
    path = backup.backup_database()
    monkeypatch.setattr(restore, "_replace", lambda *a: pytest.fail("touched"))
    with scheduler._locks["db_backup"]:
        with pytest.raises(restore.RestoreError, match="busy"):
            restore.restore(path, actor_id=boss.id, label="x")
    assert scheduler._run_exclusive("db_backup") is True  # locks released


def test_jobs_do_not_start_during_the_restore():
    with scheduler.jobs_paused() as free:
        assert free and scheduler.run_job_now("db_backup") is False


def test_site_is_closed_but_healthy_meanwhile(client, boss, login_as):
    with maintenance.closed(1) as quiet:
        assert quiet
        r = client.get("/login")
        assert r.status_code == 503 and r.headers["retry-after"] == "5"
        assert client.get("/healthz").status_code == 200
        assert client.get("/static/app.css").status_code == 200
    assert client.get("/login").status_code == 200


def test_a_running_request_holds_the_restore_back(client, db_session, boss, login_as,
                                                  monkeypatch):
    """Including its background work: that is what a bulk send is."""
    from app.services import notifications

    started, release = threading.Event(), threading.Event()

    def slow(*_a):
        started.set()
        release.wait(10)
    monkeypatch.setattr(notifications, "send_bulk_reminders", slow)
    login_as(client, boss.id)
    t = threading.Thread(target=lambda: client.post("/users/bulk/remind", data={"ids": [1]}))
    t.start()
    try:
        assert started.wait(10)
        with maintenance._cond:
            assert maintenance._active == 1
            maintenance._active += 1  # the restore request itself
        begun = time.monotonic()
        with maintenance.closed(0.3) as quiet:
            assert quiet is False and time.monotonic() - begun >= 0.3
        release.set()
        with maintenance.closed(10) as quiet:
            assert quiet is True
    finally:
        release.set()
        t.join()
        with maintenance._cond:
            maintenance._active -= 1
    assert maintenance._active == 0


def test_unconfirmed_uploads_do_not_stay(tmp_path):
    import io
    import os

    name = restore.stage(io.BytesIO(b"SQLite format 3\x00"))
    path = restore.source_path(name)
    assert path.stat().st_mode & 0o077 == 0
    restore.clean_staged()
    assert path.exists()
    os.utime(path, (1, 1))
    restore.clean_staged()
    assert not path.exists()


def test_outcomes_kept_in_memory_are_dropped():
    job_runs._unsaved["db_backup"] = {"at": "x"}
    job_runs.forget_unsaved()
    assert job_runs._unsaved == {}

"""Backups: list, download, back up now (Settings > System)."""
import sqlite3

import pytest
from sqlmodel import select

from app.models import AppUser, AuditLog, Role
from app.services import backup


@pytest.fixture(autouse=True)
def _empty_folder(db_session):
    folder = backup._backups_dir()
    for f in folder.glob("*") if folder.exists() else ():
        f.unlink()


def _login(client, session, login_as, role):
    user = session.exec(select(AppUser).where(AppUser.role == role)).first()
    if user is None:
        user = AppUser(role=role, real_name=role.value)
        session.add(user)
        session.commit()
    login_as(client, user.id)


def test_back_up_now_list_and_download(client, db_session, login_as, tmp_path):
    _login(client, db_session, login_as, Role.superadmin)
    assert "Nessun backup ancora" in client.get("/settings?group=sistema").text
    r = client.post("/settings/backups", follow_redirects=False)
    assert r.status_code == 303
    (item,) = backup.list_backups()
    assert f'/settings/backups/{item["name"]}' in client.get("/settings?group=sistema").text

    r = client.get(f"/settings/backups/{item['name']}")
    assert r.status_code == 200
    assert r.headers["cache-control"] == "no-store"
    assert "attachment" in r.headers["content-disposition"]
    copy = tmp_path / "copy.db"
    copy.write_bytes(r.content)
    with sqlite3.connect(copy) as db:  # a database that opens, not just bytes
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert db.execute("SELECT count(*) FROM app_user").fetchone()[0] >= 1
    assert db_session.exec(
        select(AuditLog).where(AuditLog.action == "download_backup")).first() is not None


@pytest.mark.parametrize("role", [Role.admin, Role.moderator, Role.user])
def test_only_the_superadmin(client, db_session, login_as, role):
    dest = backup.backup_database()
    _login(client, db_session, login_as, role)
    assert client.get(f"/settings/backups/{dest.name}").status_code == 403
    assert client.post("/settings/backups").status_code == 403
    client.cookies.clear()
    assert client.get(f"/settings/backups/{dest.name}",
                      follow_redirects=False).status_code != 200


@pytest.mark.parametrize("name", [
    "..%2Ftest.db", "..%2F..%2Fetc%2Fpasswd", "test.db", "app-*.db", "app-missing.db",
    "app-x.db.part",
])
def test_nothing_but_listed_backups(client, db_session, login_as, name):
    backup.backup_database()
    (backup._backups_dir() / "app-x.db.part").write_bytes(b"half")
    _login(client, db_session, login_as, Role.superadmin)
    assert client.get(f"/settings/backups/{name}").status_code == 404


def test_a_failed_backup_shows_on_the_card(client, db_session, login_as, monkeypatch):
    import app.scheduler as sched

    def full():
        raise OSError("disk full")

    monkeypatch.setitem(sched.job_by_id("db_backup"), "fn", full)
    _login(client, db_session, login_as, Role.superadmin)
    page = client.post("/settings/backups").text
    assert "ultimo backup è fallito" in page.replace("&#39;", "'") and "disk full" in page

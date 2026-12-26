"""Put a backup back in place of the live database, without a restart.

Everything that can go wrong with the file happens on a copy, before the site
stops: checks, then migrations. The live database is only touched at the end, by
SQLite's backup API, which replaces the content in one transaction.
"""
import logging
import secrets
import shutil
import sqlite3
import threading
import time
from contextlib import closing
from pathlib import Path

from cryptography.fernet import InvalidToken

from app import maintenance, runtime_config
from app.config import get_settings
from app.db import engine
from app.i18n import N_
from app.migrate import known_revision, run_migrations
from app.services import backup, job_runs, settings_store, streams

log = logging.getLogger("pum.restore")

STAGED_SECONDS = 3600   # an uploaded file waits this long for its confirmation
QUIET_SECONDS = 30      # for requests already running when the site closes

ERRORS = {
    "not_database": N_("This file is not a database."),
    "damaged": N_("This backup is damaged: it can't be used."),
    "not_accessflow": N_("This is a database, but not an AccessFlow backup."),
    "newer": N_("This backup was made by a newer version of AccessFlow: update AccessFlow first."),
    "no_admin": N_("This backup has no active superadmin with a password: nobody could sign in."),
    "busy": N_("Something is still running (a background job or a send). Nothing was changed: "
               "try again in a few minutes."),
    "space": N_("The file could not be saved: check the free space on the server."),
    "failed": N_("The restore failed and the previous database is still in place. "
                 "The details are in the container's log."),
}


class RestoreError(Exception):
    """code: key of ERRORS."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


# ---- Files ----

def _folder() -> Path:
    return Path(get_settings().database_path).parent / "restore"


def _remove(path: Path) -> None:
    for suffix in ("", "-wal", "-shm", "-journal"):
        path.with_name(path.name + suffix).unlink(missing_ok=True)


def clean_staged(max_age: float = STAGED_SECONDS) -> None:
    """Uploads nobody confirmed and leftovers of a crash: whole databases."""
    for path in _folder().glob("*.db*"):
        try:
            if time.time() - path.stat().st_mtime >= max_age:
                path.unlink()
        except OSError:
            pass


def stage(upload) -> str:
    """Save an uploaded file; returns the name to confirm it with."""
    clean_staged()
    path = _folder() / f"upload-{secrets.token_hex(8)}.db"
    try:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with path.open("wb") as out:
            path.chmod(0o600)
            shutil.copyfileobj(upload, out, 1024 * 1024)
    except OSError as exc:
        log.warning("could not save the uploaded backup: %s", exc)
        path.unlink(missing_ok=True)
        raise RestoreError("space") from None
    return path.name


def _staged(name: str) -> Path | None:
    return next((p for p in _folder().glob("upload-*.db") if p.name == name), None)


def source_path(name: str) -> Path | None:
    """A listed backup or a staged upload. The name comes from a URL: compared
    with what is there, never joined to a path."""
    return backup.backup_path(name) or _staged(name)


def is_upload(name: str) -> bool:
    return _staged(name) is not None


def discard(name: str) -> None:
    """Drop a staged upload. A backup of the list is never deleted here."""
    path = _staged(name)
    if path is not None:
        _remove(path)


# ---- Checks ----

def inspect(path: Path) -> dict:
    """{users, last_activity, older, secrets, unreadable}; RestoreError if the
    file can't be restored. Never writes, not even next to the file."""
    with path.open("rb") as f:
        if f.read(16) != b"SQLite format 3\x00":
            raise RestoreError("not_database")
    uri = path.resolve().as_uri() + "?immutable=1"
    try:
        with closing(sqlite3.connect(uri, uri=True)) as db:
            db.execute("PRAGMA trusted_schema=OFF")
            if db.execute("PRAGMA integrity_check(1)").fetchone() != ("ok",):
                raise RestoreError("damaged")
            return _read(db)
    except sqlite3.DatabaseError as exc:
        log.warning("backup refused: %s", exc)
        raise RestoreError("damaged") from None


def _read(db: sqlite3.Connection) -> dict:
    schema = db.execute("SELECT type, name FROM sqlite_master").fetchall()
    tables = {name for kind, name in schema if kind == "table"}
    # The app has no triggers or views: a file that does was tampered with.
    if not {"app_user", "subscription", "alembic_version", "app_setting"} <= tables \
            or any(kind in ("trigger", "view") for kind, _name in schema):
        raise RestoreError("not_accessflow")
    row = db.execute("SELECT version_num FROM alembic_version").fetchone()
    if row is None:
        raise RestoreError("not_accessflow")
    state = known_revision(row[0])
    if state is None:
        raise RestoreError("newer")
    if db.execute(
        "SELECT 1 FROM app_user WHERE role = 'superadmin' AND is_active "
        "AND password_hash IS NOT NULL AND username IS NOT NULL"
    ).fetchone() is None:
        raise RestoreError("no_admin")
    values = [v for (v,) in db.execute("SELECT value FROM app_setting")]
    return {
        "users": db.execute("SELECT count(*) FROM app_user WHERE is_active").fetchone()[0],
        "last_activity": (
            db.execute("SELECT max(created_at) FROM audit_log").fetchone()[0]
            if "audit_log" in tables else None),
        "older": state == "older",
        "secrets": len(values),
        "unreadable": sum(not _readable(v) for v in values),
    }


def _readable(value: str) -> bool:
    try:
        settings_store.decrypt(value)
        return True
    except (InvalidToken, ValueError, TypeError, AttributeError):
        return False


# ---- Restore ----

_running = threading.Lock()


def restore(source: Path, *, actor_id: int, label: str) -> None:
    """Replace the live database with `source`. RestoreError if it didn't: the
    data is then what it was before."""
    from app import scheduler

    if not _running.acquire(blocking=False):
        raise RestoreError("busy")
    work = _folder() / f"work-{secrets.token_hex(8)}.db"
    try:
        try:
            work.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            shutil.copyfile(source, work)
            work.chmod(0o600)
        except OSError as exc:
            log.warning("could not copy the backup: %s", exc)
            raise RestoreError("space") from None
        inspect(work)
        try:
            _prepare(work, actor_id, label)
        except Exception:
            log.exception("restore: could not prepare %s", label)
            raise RestoreError("failed") from None
        with scheduler.jobs_paused() as free:
            if not free:
                raise RestoreError("busy")
            with maintenance.closed(QUIET_SECONDS) as quiet:
                if not quiet:
                    raise RestoreError("busy")
                _replace(work, label)
    finally:
        _remove(work)
        _running.release()


def _prepare(work: Path, actor_id: int, label: str) -> None:
    """Bring the copy to this version and make every session sign in again."""
    run_migrations(str(work))
    live = get_settings().database_path
    with closing(sqlite3.connect(live)) as db:
        page_size = db.execute("PRAGMA page_size").fetchone()[0]
        generation = db.execute("SELECT max(session_gen) FROM app_user").fetchone()[0] or 0
        live_keys = db.execute("SELECT key_hash FROM api_key").fetchall()
    with closing(sqlite3.connect(str(work))) as db:
        if db.execute("PRAGMA page_size").fetchone()[0] != page_size:
            # The live database can't take pages of another size.
            db.execute("PRAGMA journal_mode=DELETE")
            db.execute(f"PRAGMA page_size={int(page_size)}")
            db.execute("VACUUM")
        with db:
            # Above every value a cookie may carry, from either database.
            top = max(generation,
                      db.execute("SELECT max(session_gen) FROM app_user").fetchone()[0] or 0)
            db.execute("UPDATE app_user SET session_gen = ?", (top + 1,))
            # A key revoked after the backup must not come back to life, nor the
            # API turn itself on again.
            db.execute(
                f"DELETE FROM api_key WHERE key_hash NOT IN ({','.join('?' * len(live_keys))})",
                [k for (k,) in live_keys])
            if not runtime_config.api_enabled():
                db.execute("DELETE FROM app_setting WHERE key = 'api_enabled'")
        db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    # The trace goes in the restored database: the current one is about to go.
    from sqlmodel import Session

    from app.db import make_engine
    from app.models import AppUser, Role
    from app.services import audit

    own = make_engine(str(work))
    try:
        with Session(own) as session:
            actor = session.get(AppUser, actor_id)
            same = actor is not None and actor.role == Role.superadmin
            audit.record(session, actor_id if same else None, "restore_backup",
                         detail={"file": label})
    finally:
        own.dispose()


def _replace(work: Path, label: str) -> None:
    engine.dispose()  # idle connections of the pool
    safety = backup.backup_database()
    try:
        _copy_into_live(work)
        _verify_live()
    except Exception:
        log.exception("restore of %s failed, putting the previous database back", label)
        try:
            _copy_into_live(safety)
            _verify_live()
        except Exception:
            log.critical("the previous database could not be put back by itself: "
                         "restore %s by hand", safety, exc_info=True)
        raise RestoreError("failed") from None
    finally:
        engine.dispose()
        settings_store.invalidate()  # every cached setting
        job_runs.forget_unsaved()
        streams.reset()
    log.warning("database restored from %s; the previous one is in %s", label, safety)


def _copy_into_live(source: Path) -> None:
    with closing(sqlite3.connect(str(source))) as src, \
            closing(sqlite3.connect(get_settings().database_path, timeout=30)) as live:
        src.backup(live)


def _verify_live() -> None:
    with closing(sqlite3.connect(get_settings().database_path)) as db:
        if db.execute("PRAGMA integrity_check(1)").fetchone() != ("ok",):
            raise RuntimeError("integrity check failed")
        db.execute("SELECT count(*) FROM app_user").fetchone()
        db.execute("PRAGMA wal_checkpoint(TRUNCATE)")

"""Consistent SQLite backups using the online backup API, with retention."""
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from app.config import get_settings


def _backups_dir() -> Path:
    return Path(get_settings().database_path).parent / "backups"


def list_backups() -> list[dict]:
    """[{name, size, at}], newest first. at is naive UTC like every date here."""
    out = []
    for path in _backups_dir().glob("app-*.db"):
        try:
            stat = path.stat()
        except OSError:
            continue  # removed by the retention in the meantime
        at = datetime.fromtimestamp(stat.st_mtime, timezone.utc).replace(tzinfo=None)
        out.append({"name": path.name, "size": stat.st_size, "at": at})
    return sorted(out, key=lambda b: b["at"], reverse=True)


def backup_path(name: str) -> Path | None:
    """File of a listed backup. The name comes from a URL, so it is only ever
    compared with the listing, never joined to a path."""
    return next((p for p in _backups_dir().glob("app-*.db") if p.name == name), None)


def backup_database() -> Path | None:
    settings = get_settings()
    src = Path(settings.database_path)
    if not src.exists():
        return None
    backups_dir = _backups_dir()
    backups_dir.mkdir(parents=True, exist_ok=True)
    # UTC + microseconds: local time can jump backwards (DST / tz change) and
    # produce out-of-order names, and a whole-second stamp collides if two run in
    # the same second — either way retention (below) would drop the wrong file.
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-%f")
    dest = backups_dir / f"app-{stamp}.db"

    # Write under a name retention doesn't match; a failed run (disk full, db
    # locked) used to leave a truncated app-*.db that pushed out a good backup.
    part = dest.with_suffix(".db.part")
    source = sqlite3.connect(str(src))
    target = sqlite3.connect(str(part))
    try:
        with target:
            source.backup(target)
    except BaseException:
        target.close()
        part.unlink(missing_ok=True)
        raise
    finally:
        target.close()
        source.close()
    part.replace(dest)

    # Retain the newest `keep` by actual modification time (not filename order),
    # so retention stays correct even if names ever sort oddly.
    keep = max(1, settings.backup_keep)
    existing = sorted(
        backups_dir.glob("app-*.db"), key=lambda p: p.stat().st_mtime
    )
    for old in existing[:-keep]:
        old.unlink()
    return dest

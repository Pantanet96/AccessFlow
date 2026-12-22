"""Run Alembic migrations programmatically (called on app startup)."""
from pathlib import Path

from alembic import command
from alembic.config import Config

_ROOT = Path(__file__).resolve().parent.parent


def _config() -> Config:
    cfg = Config(str(_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(_ROOT / "migrations"))
    return cfg


def run_migrations(database_path: str | None = None) -> None:
    """On the live database, or on another file (a backup about to be restored)."""
    cfg = _config()
    cfg.attributes["database_path"] = database_path  # read by migrations/env.py
    command.upgrade(cfg, "head")


def known_revision(revision: str) -> str | None:
    """"current", "older", or None for a revision this version doesn't have."""
    from alembic.script import ScriptDirectory
    from alembic.util import CommandError

    scripts = ScriptDirectory.from_config(_config())
    if revision == scripts.get_current_head():
        return "current"
    try:
        # The exact id: get_revision also accepts a prefix.
        found = scripts.get_revision(revision)
    except CommandError:
        return None
    return "older" if found is not None and found.revision == revision else None

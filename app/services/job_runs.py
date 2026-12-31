"""Outcome of the last run of each background job (Settings > Jobs, home page).

Services swallow single failures so one outage doesn't stop the whole job: a
suspension Plex refused would otherwise look like a clean run. Those places call
report(); outside a job it does nothing.
"""
import contextvars
import json
import logging
import re
from datetime import datetime, timedelta

from sqlmodel import Session

from app.i18n import N_
from app.models import utcnow
from app.services import settings_store

log = logging.getLogger("pum.jobs")

OK, PARTIAL, FAILED, SKIPPED = "ok", "partial", "failed", "skipped"

# Stored as codes and translated when shown: a run has no viewer locale.
KINDS = {
    "error": N_("Stopped by an error"),
    "expiry_scan": N_("Expiry reminders stopped by an error"),
    "reconcile": N_("Automatic suspension stopped by an error"),
    "resync_libraries": N_("Library sync stopped by an error"),
    "temp_libraries": N_("End of temporary libraries stopped by an error"),
    "library_end_reminders": N_("Notices about temporary libraries stopped by an error"),
    "expire_invites": N_("Invite expiry stopped by an error"),
    "manager_digests": N_("Manager digests stopped by an error"),
    "trial_removal_reminders": N_("Reminders of who to remove from the server stopped by an error"),
    "prune_notifications": N_("Notification history cleanup stopped by an error"),
    "suspend_failed": N_("Access not suspended: Plex refused or did not respond"),
    "sync_unreachable": N_("Libraries not synced: Plex did not respond"),
    "share_failed": N_("Libraries not updated on Plex"),
    "withdraw_failed": N_("Expired invites not withdrawn from Plex"),
    "send_failed": N_("Messages not sent"),
    "overseerr_failed": N_("Overseerr did not respond"),
    "plex_not_connected": N_("Plex is not connected"),
    "viewings_unreachable": N_("Viewings not read: no answer from the program that records them"),
    "viewings_key": N_("Viewings not read: the key was rejected"),
    "viewings_answer": N_("Viewings not read: unexpected answer from the program that records them"),
    "viewings_other_server": N_("Viewings not read: they are those of another Plex server"),
    "streams_unreachable": N_("Hours and credit not counted: Plex did not respond"),
    "stream_not_stopped": N_("Stream not stopped: Plex refused or did not respond"),
    "plex_pass_needed": N_("Stream not stopped: the Plex server needs Plex Pass"),
    "viewings_plex": N_("Viewings not read: Plex did not respond"),
}

MAX_DETAILS = 5  # per kind; the rest is only counted

_problems: contextvars.ContextVar = contextvars.ContextVar("job_problems", default=None)

# Runs the database refused to store (disk full, locked): exactly the failures
# worth showing, so they stay in memory until a later run is saved.
_unsaved: dict[str, dict] = {}

_SECRETS = (
    (re.compile(r"bot\d+:[\w-]+"), "bot***"),
    (re.compile(r"(?i)((?:token|api_?key|password|secret)[\"']?\s*[=:]\s*)[^\s&,;)]+"), r"\1***"),
    (re.compile(r"(://)[^/\s@]+@"), r"\1***@"),
)


def describe(exc: BaseException) -> str:
    """One short line for an exception, without credentials from URLs."""
    text = " ".join(f"{type(exc).__name__}: {exc}".split())
    for pattern, repl in _SECRETS:
        text = pattern.sub(repl, text)
    return text[:200]


def report(kind: str, detail: str = "") -> None:
    """Note a problem of the job running in this thread, if there is one."""
    problems = _problems.get()
    if problems is None:
        return
    entry = problems.setdefault(kind, {"kind": kind, "count": 0, "details": []})
    entry["count"] += 1
    if detail and detail not in entry["details"] and len(entry["details"]) < MAX_DETAILS:
        entry["details"].append(detail)


# Jobs that run every minute: what was stored last, to write only what changes.
_REWRITE_AFTER = timedelta(hours=1)
_stored: dict[str, dict] = {}


def run(job_id: str, fn, *, quiet: bool = False) -> str:
    """Run a job and store how it went. Never raises: returns the status.

    fn returns FAILED or SKIPPED to say so; otherwise the reports decide.
    `quiet`: store it only when the outcome changed, or once an hour."""
    token = _problems.set({})
    try:
        try:
            status = fn()
        except Exception as exc:  # noqa: BLE001 - recorded and logged below
            log.exception("job %r failed", job_id)
            report("error", describe(exc))
            status = FAILED
        problems = list(_problems.get().values())
    finally:
        _problems.reset(token)
    if status not in (FAILED, SKIPPED):
        status = PARTIAL if problems else OK
    entry = {"at": utcnow().isoformat(), "status": status, "problems": problems}
    last = _stored.get(job_id) if quiet else None
    if last is None or (last["status"], last["problems"]) != (status, problems) or (
            utcnow() - datetime.fromisoformat(last["at"]) >= _REWRITE_AFTER):
        _save(job_id, entry)
        if quiet:
            _stored[job_id] = entry
    return status


def _save(job_id: str, entry: dict) -> None:
    from app.db import engine

    try:
        with Session(engine) as session:
            settings_store.set_value(session, f"job_last_run:{job_id}", json.dumps(entry))
        _unsaved.pop(job_id, None)
    except Exception as exc:  # noqa: BLE001 - the job itself is already done
        log.warning("could not store the outcome of job %r: %s", job_id, exc)
        _unsaved[job_id] = entry


def forget_unsaved() -> None:
    """After a restore: they belong to the database that was replaced."""
    _unsaved.clear()
    _stored.clear()


def last_run(session: Session, job_id: str) -> dict | None:
    """{at, status, problems: [{label, count, details}]}, or None if unknown."""
    entry = _unsaved.get(job_id)
    if entry is None:
        raw = settings_store.get_value(session, f"job_last_run:{job_id}")
        if not raw:
            return None
        entry = json.loads(raw)
    return {
        "at": datetime.fromisoformat(entry["at"]),
        "status": entry["status"],
        "problems": [
            {**p, "label": KINDS.get(p["kind"], p["kind"])} for p in entry["problems"]
        ],
    }

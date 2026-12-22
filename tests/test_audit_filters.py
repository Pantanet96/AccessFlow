import re
from datetime import datetime

from sqlmodel import select

from app.models import AppUser, AuditLog, Role
from app.routers import audit as audit_router
from app.services import audit


def _mk(session, role, name):
    u = AppUser(role=role, real_name=name)
    session.add(u)
    session.commit()
    session.refresh(u)
    return u


def _log(session, actor, action, target=None, at=None):
    row = AuditLog(actor_id=actor.id if actor else None, action=action,
                   target_type="app_user" if target else None,
                   target_id=str(target.id) if target else None)
    if at:
        row.created_at = at
    session.add(row)
    session.commit()
    session.refresh(row)
    return row.id


def _keys(client, **params):
    """Actions listed on the page, newest first."""
    import re
    r = client.get("/audit", params={"tab": "activity", **params})
    assert r.status_code == 200
    return re.findall(r"<strong>[^<]+:</strong> ([a-z_]+)</div>\s*<div><strong>", r.text)


def _setup(client, db_session, login_as):
    db_session.exec(AuditLog.__table__.delete())
    db_session.commit()
    admin = _mk(db_session, Role.admin, "Filter Admin")
    login_as(client, admin.id)
    return admin


def test_person_matches_author_and_target(client, db_session, login_as):
    admin = _setup(client, db_session, login_as)
    bob = _mk(db_session, Role.user, "Bob")
    _log(db_session, bob, "update_profile")
    _log(db_session, admin, "change_role", bob)
    _log(db_session, admin, "settings_smtp")
    _log(db_session, None, "invite_expired")
    assert _keys(client, person=bob.id) == ["change_role", "update_profile"]
    assert _keys(client, person="system") == ["invite_expired"]
    assert _keys(client, person=bob.id, action="change_role") == ["change_role"]


def test_dates_are_local_days_both_included(client, db_session, login_as):
    admin = _setup(client, db_session, login_as)
    # Europe/Rome in July is UTC+2: 9 July 22:30 UTC is already the 10th.
    _log(db_session, admin, "change_role", at=datetime(2026, 7, 9, 21, 59))
    _log(db_session, admin, "change_plan", at=datetime(2026, 7, 9, 22, 30))
    _log(db_session, admin, "delete_plan", at=datetime(2026, 7, 10, 21, 59))
    _log(db_session, admin, "edit_plan", at=datetime(2026, 7, 10, 22, 0))
    day = "2026-07-10"
    assert _keys(client, date_from=day, date_to=day) == ["delete_plan", "change_plan"]
    assert _keys(client, date_to="2026-07-09") == ["change_role"]


def test_bad_values_are_ignored(client, db_session, login_as):
    admin = _setup(client, db_session, login_as)
    _log(db_session, admin, "edit_plan")
    for bad in ("x", "²", "-1", "9" * 30):
        assert _keys(client, person=bad, before=bad, date_from=bad) == ["edit_plan"]
    assert _keys(client, date_from="0001-01-01", date_to="9999-12-31") == ["edit_plan"]


def test_older_pages_keep_the_filters(client, db_session, login_as, monkeypatch):
    monkeypatch.setattr(audit_router, "PAGE_SIZE", 2)
    admin = _setup(client, db_session, login_as)
    ids = [_log(db_session, admin, "edit_plan") for _ in range(4)]
    _log(db_session, admin, "delete_plan")
    first = client.get("/audit?action=edit_plan").text
    assert f"action=edit_plan&amp;before={ids[2]}" in first
    last = client.get(f"/audit?action=edit_plan&before={ids[2]}").text
    assert last.count('class="audit-item"') == 2
    # Exactly the last page: no further "older" link.
    assert not re.search(r'href="[^"]*before=', last)


def test_no_match_message_and_moderator_stays_out(client, db_session, login_as):
    _setup(client, db_session, login_as)
    r = client.get("/audit?action=nothing", headers={"accept-language": "en"})
    assert 'class="audit-item"' not in r.text
    mod = _mk(db_session, Role.moderator, "Filter Mod")
    login_as(client, mod.id)
    assert 'name="date_from"' not in client.get("/audit?tab=activity&action=login").text


def test_every_recorded_action_has_a_label():
    import pathlib
    import re
    keys = set()
    for f in pathlib.Path("app").rglob("*.py"):
        for m in re.finditer(r'audit\.record\(\s*session,\s*[^,]+,\s*"([a-z_]+)"', f.read_text()):
            keys.add(m[1])
    assert len(keys) > 30
    assert keys - set(audit._ACTION_LABELS) == set()

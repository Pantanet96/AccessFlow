from sqlmodel import select

from app.models import AppUser, Role


def _mk(session, role, name, manager_id=None):
    u = AppUser(role=role, real_name=name, manager_id=manager_id)
    session.add(u)
    session.commit()
    session.refresh(u)
    return u


def test_users_list_flags_email_turned_off(client, db_session, login_as):
    # One click in Gmail turns the emails off without the user opening the
    # app: the list is the only place an admin can notice it.
    admin = _mk(db_session, Role.admin, "FlagAdmin")
    muted = AppUser(role=Role.user, real_name="MutedUser",
                    notify_email="muted@x.com", notify_via_email=False)
    db_session.add(muted)
    db_session.commit()
    login_as(client, admin.id)
    page = client.get("/users").text
    # Table row and phone card.
    assert page.count('data-flag="email-off"') == 2


def test_users_list_no_email_flag_by_default(client, db_session, login_as):
    admin = _mk(db_session, Role.admin, "FlagAdmin2")
    db_session.add(AppUser(role=Role.user, real_name="Loud", notify_email="loud@x.com"))
    # Emails "off" but no address on file: nothing was ever going to be sent.
    db_session.add(AppUser(role=Role.user, real_name="NoAddr", notify_via_email=False))
    db_session.commit()
    login_as(client, admin.id)
    assert 'data-flag="email-off"' not in client.get("/users").text


def test_users_list_requires_login(client):
    resp = client.get("/users", follow_redirects=False)
    assert resp.status_code == 303
    assert resp.headers["location"] == "/login"


def test_plain_user_redirected_to_profile(client, db_session, login_as):
    u = _mk(db_session, Role.user, "Plain")
    login_as(client, u.id)
    resp = client.get("/users", follow_redirects=False)
    assert resp.status_code == 303
    assert resp.headers["location"] == "/profile"


def test_moderator_sees_only_assigned(client, db_session, login_as):
    mod = _mk(db_session, Role.moderator, "ModX")
    _mk(db_session, Role.user, "MineUser", manager_id=mod.id)
    _mk(db_session, Role.user, "OtherUser")
    login_as(client, mod.id)
    resp = client.get("/users")
    assert resp.status_code == 200
    assert "MineUser" in resp.text
    assert "OtherUser" not in resp.text


def test_admin_can_assign_manager(client, db_session, login_as):
    admin = _mk(db_session, Role.admin, "AdminX")
    mod = _mk(db_session, Role.moderator, "ModY")
    target = _mk(db_session, Role.user, "Target")
    login_as(client, admin.id)
    resp = client.post(
        f"/users/{target.id}/manager",
        data={"manager_id": str(mod.id)},
        follow_redirects=False,
    )
    assert resp.status_code == 303
    db_session.commit()
    refreshed = db_session.get(AppUser, target.id)
    assert refreshed.manager_id == mod.id


def test_moderator_cannot_assign_manager(client, db_session, login_as):
    mod = _mk(db_session, Role.moderator, "ModZ")
    target = _mk(db_session, Role.user, "T2", manager_id=mod.id)
    login_as(client, mod.id)
    resp = client.post(
        f"/users/{target.id}/manager",
        data={"manager_id": str(mod.id)},
        follow_redirects=False,
    )
    assert resp.status_code == 403


def test_delete_orphan_protection_via_route(client, db_session, login_as):
    admin = _mk(db_session, Role.admin, "AdminDel")
    mod = _mk(db_session, Role.moderator, "MgrToDel")
    _mk(db_session, Role.user, "StillAssigned", manager_id=mod.id)
    login_as(client, admin.id)
    resp = client.post(f"/users/{mod.id}/delete", follow_redirects=False)
    assert resp.status_code == 400
    db_session.commit()
    assert db_session.get(AppUser, mod.id).is_active is True


def test_superadmin_change_role(client, db_session, login_as):
    # log in as the seeded superadmin
    from app.models import AppUser as AU

    admin = db_session.exec(
        select(AU).where(AU.role == Role.superadmin)
    ).first()
    target = _mk(db_session, Role.user, "Promote")
    login_as(client, admin.id)
    resp = client.post(
        f"/users/{target.id}/role",
        data={"role": "moderator"},
        follow_redirects=False,
    )
    assert resp.status_code == 303
    db_session.commit()
    assert db_session.get(AppUser, target.id).role == Role.moderator


def test_profile_self_edit(client, db_session, login_as):
    u = _mk(db_session, Role.user, "Self")
    u.plex_email = "self@example.com"
    db_session.add(u)
    db_session.commit()
    login_as(client, u.id)
    resp = client.post(
        "/profile",
        data={
            "real_name": "Self Edited",
            "notify_email": "",
            "telegram_id": "555",
            "locale": "en",
        },
        follow_redirects=False,
    )
    assert resp.status_code == 303
    db_session.commit()
    refreshed = db_session.get(AppUser, u.id)
    assert refreshed.real_name == "Self Edited"
    assert refreshed.telegram_id == "555"
    assert refreshed.locale == "en"
    assert refreshed.notify_email is None


def test_profile_rejects_telegram_id_of_another_user(client, db_session, login_as):
    # The bot link flow already refused this; typing the id bypassed it and the
    # other chat got this account's notifications (and bot lookups mixed up).
    owner = _mk(db_session, Role.user, "Owner")
    owner.telegram_id = "777"
    db_session.add(owner)
    db_session.commit()
    u = _mk(db_session, Role.user, "Squatter")
    login_as(client, u.id)
    resp = client.post("/profile", data={"real_name": "Squatter", "telegram_id": "777",
                                         "locale": "en"}, follow_redirects=False)
    assert resp.status_code == 303
    assert "tg=taken" in resp.headers["location"]
    db_session.expire_all()
    assert db_session.get(AppUser, u.id).telegram_id is None


def test_manager_assign_redirects_to_next(client, db_session, login_as):
    admin = _mk(db_session, Role.admin, "AdminNext")
    mod = _mk(db_session, Role.moderator, "ModNext")
    target = _mk(db_session, Role.user, "TargetNext")
    login_as(client, admin.id)
    resp = client.post(
        f"/users/{target.id}/manager",
        data={"manager_id": str(mod.id), "next": f"/users/{target.id}/subscription"},
        follow_redirects=False,
    )
    assert resp.status_code == 303
    assert resp.headers["location"] == f"/users/{target.id}/subscription"


def test_manager_assign_rejects_unsafe_next(client, db_session, login_as):
    admin = _mk(db_session, Role.admin, "AdminNext2")
    target = _mk(db_session, Role.user, "TargetNext2")
    login_as(client, admin.id)
    resp = client.post(
        f"/users/{target.id}/manager",
        data={"manager_id": "", "next": "//evil.com/steal"},
        follow_redirects=False,
    )
    assert resp.status_code == 303
    assert resp.headers["location"] == "/users"


def test_manager_assign_rejects_backslash_redirect(client, db_session, login_as):
    admin = _mk(db_session, Role.admin, "AdminNext4")
    target = _mk(db_session, Role.user, "TargetNext4")
    login_as(client, admin.id)
    resp = client.post(
        f"/users/{target.id}/manager",
        data={"manager_id": "", "next": "/\\evil.com/steal"},
        follow_redirects=False,
    )
    assert resp.status_code == 303
    assert resp.headers["location"] == "/users"


def test_manager_assign_default_next_unchanged(client, db_session, login_as):
    admin = _mk(db_session, Role.admin, "AdminNext3")
    target = _mk(db_session, Role.user, "TargetNext3")
    login_as(client, admin.id)
    resp = client.post(
        f"/users/{target.id}/manager",
        data={"manager_id": ""},
        follow_redirects=False,
    )
    assert resp.status_code == 303
    assert resp.headers["location"] == "/users"


def test_rename_redirects_to_next(client, db_session, login_as):
    admin = _mk(db_session, Role.admin, "AdminRenNext")
    target = _mk(db_session, Role.user, "RenNextTarget")
    login_as(client, admin.id)
    resp = client.post(
        f"/users/{target.id}/name",
        data={"real_name": "Renamed", "next": f"/users/{target.id}/subscription"},
        follow_redirects=False,
    )
    assert resp.headers["location"] == f"/users/{target.id}/subscription"


def test_role_change_redirects_to_next(client, db_session, login_as):
    admin = db_session.exec(select(AppUser).where(AppUser.role == Role.superadmin)).first()
    target = _mk(db_session, Role.user, "RoleNextTarget")
    login_as(client, admin.id)
    resp = client.post(
        f"/users/{target.id}/role",
        data={"role": "moderator", "next": f"/users/{target.id}/subscription"},
        follow_redirects=False,
    )
    assert resp.headers["location"] == f"/users/{target.id}/subscription"


def test_delete_user_redirects_to_next_on_success(client, db_session, login_as):
    admin = _mk(db_session, Role.admin, "AdminDelNext")
    target = _mk(db_session, Role.user, "DelNextTarget")
    login_as(client, admin.id)
    resp = client.post(
        f"/users/{target.id}/delete",
        data={"next": "/users/999/subscription"},
        follow_redirects=False,
    )
    assert resp.status_code == 303
    assert resp.headers["location"] == "/users/999/subscription"


def test_delete_can_take_them_off_plex_too(client, db_session, login_as, monkeypatch):
    """Once deleted they are in no list: still on the server, nobody would notice."""
    from app.services import plex_service
    removed, down = [], []

    def remove_friend(email):
        if down:
            raise RuntimeError("no Plex")
        removed.append(email)

    monkeypatch.setattr(plex_service, "remove_friend", remove_friend)
    login_as(client, _mk(db_session, Role.admin, "AdminDelPlex").id)
    people = {}
    for name, email in (("Ann", "ann@example.com"), ("Bob", "bob@example.com"), ("Cid", None), ("Mod", "mod@example.com")):
        people[name] = _mk(db_session, Role.moderator if name == "Mod" else Role.user, name)
        people[name].plex_email = email
        db_session.add(people[name])
    db_session.commit()
    _mk(db_session, Role.user, "Managed", manager_id=people["Mod"].id)

    def delete(name, **data):
        resp = client.post(f"/users/{people[name].id}/delete", data=data, follow_redirects=False)
        db_session.expire_all()
        return resp

    page = client.get("/users").text
    on_plex = [name for name in ("Ann", "Cid")
               if "data-on-plex" in page.split(f'data-delete-user="{people[name].id}"')[1].split(">")[0]]
    assert on_plex == ["Ann"] and page.count('name="remove_plex"') == 1

    down.append(True)
    resp = delete("Ann", remove_plex="1")
    assert resp.status_code == 503 and people["Ann"].is_active and people["Ann"].plex_removed_at is None
    down.clear()
    # Somebody who still manages people stays, and on Plex too.
    assert delete("Mod", remove_plex="1").status_code == 400 and removed == []
    assert delete("Ann", remove_plex="1").status_code == 303
    assert removed == ["ann@example.com"] and not people["Ann"].is_active and people["Ann"].plex_removed_at
    assert delete("Bob").status_code == 303 and delete("Cid", remove_plex="1").status_code == 303
    assert removed == ["ann@example.com"] and not people["Bob"].is_active and people["Bob"].plex_removed_at is None
    assert not people["Cid"].is_active and people["Cid"].plex_removed_at is None


def test_delete_orphan_error_ignores_next(client, db_session, login_as):
    # OrphanError renders the list directly (unchanged) — never a redirect,
    # so `next` must NOT apply here (deleting a manager routes you back to
    # the list to reassign their users, regardless of where you came from).
    admin = _mk(db_session, Role.admin, "AdminDel2")
    mod = _mk(db_session, Role.moderator, "MgrToDel2")
    _mk(db_session, Role.user, "StillAssigned2", manager_id=mod.id)
    login_as(client, admin.id)
    resp = client.post(
        f"/users/{mod.id}/delete",
        data={"next": "/users/1/subscription"},
        follow_redirects=False,
    )
    assert resp.status_code == 400


def test_users_mobile_cards_present_with_status_badges(client, db_session, login_as):
    from app.services import subscriptions as sub_svc

    admin = _mk(db_session, Role.admin, "AdminCards")
    login_as(client, admin.id)

    off_user = _mk(db_session, Role.user, "OffUser")
    off_user.is_active = False
    db_session.add(off_user)

    suspended_user = _mk(db_session, Role.user, "SuspendedUser")
    suspended_user.access_suspended = True
    db_session.add(suspended_user)
    db_session.commit()

    resp = client.get("/users")
    assert resp.status_code == 200
    assert 'id="usersCards"' in resp.text
    # una card per utente, tap verso il dettaglio
    assert f'href="/users/{off_user.id}/subscription"' in resp.text
    assert f'href="/users/{suspended_user.id}/subscription"' in resp.text
    # markup della card (non della tabella): id univoco della lista mobile
    cards_section = resp.text.split('id="usersCards"')[1].split("</ul>")[0]
    assert "badge--cancelled" in cards_section  # Off
    assert "badge--suspended" in cards_section  # Suspended


def test_users_filters_open_in_a_sheet(client, db_session, login_as):
    admin = _mk(db_session, Role.admin, "AdminFilters")
    login_as(client, admin.id)
    resp = client.get("/users")
    assert resp.status_code == 200
    html = resp.text
    # Filters button opens a modal <dialog> (drawer / bottom sheet).
    assert 'id="filtersOpen"' in html and 'aria-controls="filtersDialog"' in html
    assert '<dialog id="filtersDialog" class="filters-sheet"' in html
    assert 'id="filterCount"' in html
    # One multi-select group per filter; admins also get Manager.
    for facet in ("status", "sub", "expcat", "role", "manager"):
        assert f'data-facet="{facet}"' in html
    # Search stays outside the sheet, always visible.
    assert html.index('id="userSearch"') < html.index('id="filtersDialog"')
    # Sort direction: two arrow buttons, ascending pressed by default.
    assert 'data-dir="asc" aria-pressed="true"' in html
    assert 'data-dir="desc" aria-pressed="false"' in html


def test_users_filters_sheet_hides_manager_for_moderators(client, db_session, login_as):
    mod = _mk(db_session, Role.moderator, "ModFilters")
    login_as(client, mod.id)
    resp = client.get("/users")
    assert resp.status_code == 200
    assert 'data-facet="status"' in resp.text
    assert 'data-facet="manager"' not in resp.text


def test_users_table_headers_are_sortable(client, db_session, login_as):
    admin = _mk(db_session, Role.admin, "AdminSort")
    login_as(client, admin.id)
    resp = client.get("/users")
    assert resp.status_code == 200
    # Clickable headers for the sortable columns (Channels/Actions are not).
    for key in ("name", "state", "plan", "expts", "manager"):
        assert f'class="th-sort" data-sort="{key}"' in resp.text
    assert 'data-sort="channels"' not in resp.text
    # Each header has a Sort option in the sheet, so the phone cards (no
    # table headers) can reach every order the headers can.
    for key in ("name", "state", "plan", "expts", "manager", "role"):
        assert f'name="sortKey" value="{key}"' in resp.text


def test_cannot_demote_manager_with_assigned_users(client, db_session, login_as):
    # Same guard as delete: demoted, their users would point at a plain user
    # (digests go on, reports drop them) and demote-then-delete skipped it.
    boss = db_session.exec(select(AppUser).where(AppUser.role == Role.superadmin)).first()
    mod = _mk(db_session, Role.moderator, "Keeper")
    _mk(db_session, Role.user, "Kept", manager_id=mod.id)
    login_as(client, boss.id)
    resp = client.post(f"/users/{mod.id}/role", data={"role": "user"},
                       follow_redirects=False)
    assert resp.status_code == 400
    db_session.expire_all()
    assert db_session.get(AppUser, mod.id).role == Role.moderator

    # A manager with nobody assigned can still be demoted.
    empty = _mk(db_session, Role.moderator, "Idle")
    resp = client.post(f"/users/{empty.id}/role", data={"role": "user"},
                       follow_redirects=False)
    assert resp.status_code == 303
    db_session.expire_all()
    assert db_session.get(AppUser, empty.id).role == Role.user


def test_confirm_dialogs_survive_apostrophes(client, db_session, login_as):
    # confirm('{{ _(...) }}') broke on the first apostrophe ("user's" in en):
    # a SyntaxError, so the form submitted with no confirmation at all.
    import re
    from html.parser import HTMLParser

    class Handlers(HTMLParser):
        found = []

        def handle_starttag(self, tag, attrs):
            self.found += [v for k, v in attrs if k == "onsubmit" and "confirm" in v]

    boss = db_session.exec(select(AppUser).where(AppUser.role == Role.superadmin)).first()
    login_as(client, boss.id)
    client.cookies.set("locale", "en")
    parser = Handlers()
    parser.feed(client.get("/users").text)
    assert parser.found
    js_string = r'"(?:[^"\\]|\\.)*"'
    for handler in parser.found:
        assert re.fullmatch(rf"return confirm\({js_string}\);", handler), handler


def test_deleted_user_cookie_stays_dead_after_reactivation(client, db_session, login_as):
    u = _mk(db_session, Role.user, "Revoked")
    login_as(client, u.id)
    assert client.get("/profile", follow_redirects=False).status_code == 200
    from app.services import users as users_svc

    users_svc.soft_delete(db_session, u)
    u.is_active = True  # e.g. restored by hand in the DB
    db_session.add(u)
    db_session.commit()
    assert client.get("/profile", follow_redirects=False).status_code == 303


def test_manager_assign_non_numeric_is_ignored(client, db_session, login_as):
    admin = _mk(db_session, Role.admin, "AdminNum")
    target = _mk(db_session, Role.user, "TargetNum")
    login_as(client, admin.id)
    resp = client.post(f"/users/{target.id}/manager", data={"manager_id": "abc"},
                       follow_redirects=False)
    assert resp.status_code == 303


def test_dismiss_next_never_points_at_post_route(client, db_session, login_as):
    # A page rendered by a POST handler (here a 400 from /role) carried its own
    # POST-only path as `next`: dismissing the banner then answered 405.
    boss = db_session.exec(select(AppUser).where(AppUser.role == Role.superadmin)).first()
    mod = _mk(db_session, Role.moderator, "KeeperB")
    _mk(db_session, Role.user, "KeptB", manager_id=mod.id)
    login_as(client, boss.id)
    resp = client.post(f"/users/{mod.id}/role", data={"role": "user"})
    assert resp.status_code == 400
    assert f'name="next" value="/users/{mod.id}/role"' not in resp.text


# ---- Redesign (KPI, quick filters, no inline edits) ----

import re
from datetime import timedelta


def _kpi(page, key):
    m = re.search(r'data-kpi="%s".*?data-kpi-count[^>]*>(\d+)<' % key, page, re.S)
    assert m, f"KPI {key} not found"
    return int(m.group(1))


def _sub(session, user, days):
    from app.models import Plan, utcnow
    from app.services import subscriptions as sub_svc

    plan = session.exec(select(Plan).where(Plan.slug == "bronze")).one()
    sub = sub_svc.create_subscription(session, user, plan)
    sub.expiry_at = utcnow() + timedelta(days=days)
    session.add(sub)
    session.commit()
    return sub


def test_users_list_kpis_count_states(client, db_session, login_as):
    admin = _mk(db_session, Role.admin, "KpiAdmin")
    far = _mk(db_session, Role.user, "KpiFar")
    soon = _mk(db_session, Role.user, "KpiSoon")
    susp = _mk(db_session, Role.user, "KpiSusp")
    off = _mk(db_session, Role.user, "KpiOff")
    _sub(db_session, far, 60)
    _sub(db_session, soon, 3)
    susp.access_suspended = True
    off.is_active = False
    db_session.add_all([susp, off])
    db_session.commit()
    login_as(client, admin.id)

    page = client.get("/users").text
    visible = len(db_session.exec(select(AppUser)).all())
    assert _kpi(page, "all") == visible
    assert _kpi(page, "active") == 1
    assert _kpi(page, "soon") == 1
    assert _kpi(page, "attention") == 1


def test_users_list_kpis_scoped_to_moderator(client, db_session, login_as):
    mod = _mk(db_session, Role.moderator, "KpiMod")
    other = _mk(db_session, Role.moderator, "KpiOtherMod")
    mine = _mk(db_session, Role.user, "KpiMine", manager_id=mod.id)
    _mk(db_session, Role.user, "KpiTheirs1", manager_id=other.id)
    _mk(db_session, Role.user, "KpiTheirs2", manager_id=other.id)
    _sub(db_session, mine, 3)
    login_as(client, mod.id)

    page = client.get("/users").text
    assert _kpi(page, "all") == 1
    assert _kpi(page, "soon") == 1


def test_users_list_has_no_inline_edit_forms(client, db_session, login_as):
    superadmin = db_session.exec(select(AppUser).where(AppUser.role == Role.superadmin)).first()
    target = _mk(db_session, Role.user, "NoInlineTarget")
    login_as(client, superadmin.id)

    page = client.get("/users").text
    assert f'action="/users/{target.id}/role"' not in page
    assert f'action="/users/{target.id}/manager"' not in page
    assert 'name="real_name"' not in page
    # Delete moved into the row's "⋯" menu.
    menu = page.split(f'id="rowMenu-{target.id}"')[1].split("</details>")[0]
    assert f'data-delete-user="{target.id}"' in menu


def test_users_list_rows_carry_state(client, db_session, login_as):
    admin = _mk(db_session, Role.admin, "StateAdmin")
    susp = _mk(db_session, Role.user, "StateSusp")
    susp.access_suspended = True
    db_session.add(susp)
    db_session.commit()
    login_as(client, admin.id)

    page = client.get("/users").text
    table = page.split('id="usersTable"')[1].split("</table>")[0]
    cards = page.split('id="usersCards"')[1].split("</ul>")[0]
    for part in (table, cards):
        assert 'data-state="suspended"' in part


def test_users_list_manager_count_scoped_to_moderator(client, db_session, login_as):
    # The subtitle counts the managers of the users the viewer can see, not
    # every admin/moderator on the server.
    mod = _mk(db_session, Role.moderator, "CountMod")
    other = _mk(db_session, Role.moderator, "CountOtherMod")
    _mk(db_session, Role.admin, "CountAdmin")
    _mk(db_session, Role.user, "CountMine", manager_id=mod.id)
    _mk(db_session, Role.user, "CountTheirs", manager_id=other.id)
    login_as(client, mod.id)
    assert 'data-managers="1"' in client.get("/users").text

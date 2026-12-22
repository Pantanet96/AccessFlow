from sqlmodel import select

from app.models import AppUser, Renewal, RenewalStatus, Role
from app.services import subscriptions as svc


def _mk(session, role, name, manager_id=None):
    u = AppUser(role=role, real_name=name, manager_id=manager_id)
    session.add(u)
    session.commit()
    session.refresh(u)
    return u


def _plan(session, slug):
    from app.models import Plan

    return session.exec(select(Plan).where(Plan.slug == slug)).one()


def test_moderator_renew_assigned_user_flow(client, db_session, login_as):
    mod = _mk(db_session, Role.moderator, "ModR")
    user = _mk(db_session, Role.user, "Assigned", manager_id=mod.id)
    bronze = _plan(db_session, "bronze")
    sub = svc.create_subscription(db_session, user, bronze)
    login_as(client, mod.id)

    # create pending renewal
    resp = client.post(f"/subscriptions/{sub.id}/renew", follow_redirects=False)
    assert resp.status_code == 303
    db_session.commit()
    r = db_session.exec(
        select(Renewal).where(Renewal.subscription_id == sub.id)
    ).one()
    assert r.status == RenewalStatus.pending

    # mark paid with causale
    resp = client.post(
        f"/renewals/{r.id}/pay",
        data={"causale": "paypal amici"},
        follow_redirects=False,
    )
    assert resp.status_code == 303
    db_session.commit()
    db_session.refresh(r)
    assert r.status == RenewalStatus.paid and r.causale == "paypal amici"


def test_first_paid_setup_records_payment(client, db_session, login_as):
    # First paid setup must log a paid renewal so it shows in the reports page.
    from app.models import RenewalStatus
    from app.services import reports as reports_svc

    admin = _mk(db_session, Role.admin, "AdmPay")
    user = _mk(db_session, Role.user, "PayU")
    login_as(client, admin.id)
    resp = client.post(
        f"/users/{user.id}/subscription/plan",
        data={"plan_slug": "gold", "trial_days": "", "periods": "1"},
        follow_redirects=False,
    )
    assert resp.status_code == 303
    db_session.commit()
    sub = svc.get_active_subscription(db_session, user.id)
    r = db_session.exec(
        select(Renewal).where(Renewal.subscription_id == sub.id)
    ).one()
    gold = _plan(db_session, "gold")
    assert r.status == RenewalStatus.paid and r.amount_cents == gold.price_cents
    # money is now visible in earnings for the current month
    assert reports_svc.earnings(db_session)["current_collected"] >= gold.price_cents


def test_admin_set_expiry_override(client, db_session, login_as):
    admin = _mk(db_session, Role.admin, "AdmExp")
    user = _mk(db_session, Role.user, "U", manager_id=admin.id)
    bronze = _plan(db_session, "bronze")
    sub = svc.create_subscription(db_session, user, bronze)
    login_as(client, admin.id)
    resp = client.post(
        f"/users/{user.id}/subscription/expiry",
        data={"expiry_date": "2027-03-15"},
        follow_redirects=False,
    )
    assert resp.status_code == 303
    db_session.refresh(sub)
    assert sub.expiry_at.date().isoformat() == "2027-03-15"


def test_moderator_cannot_set_expiry(client, db_session, login_as):
    mod = _mk(db_session, Role.moderator, "ModExp")
    user = _mk(db_session, Role.user, "U2", manager_id=mod.id)
    bronze = _plan(db_session, "bronze")
    svc.create_subscription(db_session, user, bronze)
    login_as(client, mod.id)
    resp = client.post(
        f"/users/{user.id}/subscription/expiry",
        data={"expiry_date": "2027-03-15"},
        follow_redirects=False,
    )
    assert resp.status_code == 403


def test_moderator_cannot_renew_unassigned(client, db_session, login_as):
    mod = _mk(db_session, Role.moderator, "ModU")
    other = _mk(db_session, Role.user, "NotMine")
    bronze = _plan(db_session, "bronze")
    sub = svc.create_subscription(db_session, other, bronze)
    login_as(client, mod.id)
    resp = client.post(f"/subscriptions/{sub.id}/renew", follow_redirects=False)
    assert resp.status_code == 403


def test_moderator_cannot_change_to_free_plan(client, db_session, login_as):
    mod = _mk(db_session, Role.moderator, "ModF")
    user = _mk(db_session, Role.user, "U", manager_id=mod.id)
    login_as(client, mod.id)
    resp = client.post(
        f"/users/{user.id}/subscription/plan",
        data={"plan_slug": "family_friends", "trial_days": ""},
        follow_redirects=False,
    )
    assert resp.status_code == 403


def test_admin_can_assign_any_plan(client, db_session, login_as):
    admin = _mk(db_session, Role.admin, "AdminP")
    user = _mk(db_session, Role.user, "U2")
    login_as(client, admin.id)
    resp = client.post(
        f"/users/{user.id}/subscription/plan",
        data={"plan_slug": "gold", "trial_days": ""},
        follow_redirects=False,
    )
    assert resp.status_code == 303
    db_session.commit()
    sub = svc.get_active_subscription(db_session, user.id)
    assert sub is not None and sub.plan_id == _plan(db_session, "gold").id


def test_create_with_backdated_start(client, db_session, login_as):
    from datetime import datetime

    from dateutil.relativedelta import relativedelta

    admin = _mk(db_session, Role.admin, "AdminBack")
    user = _mk(db_session, Role.user, "Paying")
    login_as(client, admin.id)
    resp = client.post(
        f"/users/{user.id}/subscription/plan",
        data={"plan_slug": "gold", "trial_days": "", "start_date": "2026-01-15"},
        follow_redirects=False,
    )
    assert resp.status_code == 303
    db_session.commit()
    sub = svc.get_active_subscription(db_session, user.id)
    assert sub.start_at.date() == datetime(2026, 1, 15).date()
    # Gold = 12 months -> expiry back-dated accordingly
    assert sub.expiry_at.date() == (datetime(2026, 1, 15) + relativedelta(months=12)).date()


def test_change_plan_ignores_start_date(client, db_session, login_as):
    from datetime import datetime

    admin = _mk(db_session, Role.admin, "AdminChg")
    user = _mk(db_session, Role.user, "HasSub")
    bronze = _plan(db_session, "bronze")
    existing = svc.create_subscription(db_session, user, bronze)
    original_expiry = existing.expiry_at
    login_as(client, admin.id)
    # change to gold with a start_date -> start_date ignored, paid->paid keeps expiry
    client.post(
        f"/users/{user.id}/subscription/plan",
        data={"plan_slug": "gold", "start_date": "2020-01-01"},
        follow_redirects=False,
    )
    db_session.commit()
    sub = svc.get_active_subscription(db_session, user.id)
    assert sub.expiry_at == original_expiry


def test_change_plan_from_family_friends_with_start_records_payment(
    client, db_session, login_as
):
    # Upgrading F&F -> paid with a manual start date is an up-front payment
    # (mirrors first-paid-setup); it must be logged as a paid renewal.
    from app.services import reports as reports_svc

    admin = _mk(db_session, Role.admin, "AdminFFUpg")
    user = _mk(db_session, Role.user, "FFtoPaid")
    ff = _plan(db_session, "family_friends")
    svc.create_subscription(db_session, user, ff)
    login_as(client, admin.id)
    resp = client.post(
        f"/users/{user.id}/subscription/plan",
        data={"plan_slug": "gold", "start_date": "2026-01-01", "periods": "1"},
        follow_redirects=False,
    )
    assert resp.status_code == 303
    db_session.commit()
    sub = svc.get_active_subscription(db_session, user.id)
    gold = _plan(db_session, "gold")
    r = db_session.exec(
        select(Renewal).where(Renewal.subscription_id == sub.id)
    ).one()
    assert r.status == RenewalStatus.paid and r.amount_cents == gold.price_cents
    rows = reports_svc.paid_renewals(db_session)
    assert any(row["amount_cents"] == gold.price_cents for row in rows)


def test_change_plan_from_trial_with_start_records_payment(
    client, db_session, login_as
):
    from app.services import reports as reports_svc

    admin = _mk(db_session, Role.admin, "AdminTrialUpg")
    user = _mk(db_session, Role.user, "TrialToPaid")
    trial = _plan(db_session, "trial")
    svc.create_subscription(db_session, user, trial, trial_days=7)
    login_as(client, admin.id)
    resp = client.post(
        f"/users/{user.id}/subscription/plan",
        data={"plan_slug": "gold", "start_date": "2026-01-01", "periods": "1"},
        follow_redirects=False,
    )
    assert resp.status_code == 303
    db_session.commit()
    sub = svc.get_active_subscription(db_session, user.id)
    gold = _plan(db_session, "gold")
    r = db_session.exec(
        select(Renewal).where(Renewal.subscription_id == sub.id)
    ).one()
    assert r.status == RenewalStatus.paid and r.amount_cents == gold.price_cents
    rows = reports_svc.paid_renewals(db_session)
    assert any(row["amount_cents"] == gold.price_cents for row in rows)


def test_user_can_view_own_but_not_renew(client, db_session, login_as):
    user = _mk(db_session, Role.user, "Owner")
    bronze = _plan(db_session, "bronze")
    sub = svc.create_subscription(db_session, user, bronze)
    login_as(client, user.id)
    # can view
    assert client.get(f"/users/{user.id}/subscription").status_code == 200
    # cannot renew
    resp = client.post(f"/subscriptions/{sub.id}/renew", follow_redirects=False)
    assert resp.status_code == 403


def test_user_cannot_view_others_subscription(client, db_session, login_as):
    user = _mk(db_session, Role.user, "A")
    other = _mk(db_session, Role.user, "B")
    login_as(client, user.id)
    resp = client.get(f"/users/{other.id}/subscription", follow_redirects=False)
    assert resp.status_code == 403


def test_subscription_detail_shows_account_panel_for_manager(client, db_session, login_as):
    admin = _mk(db_session, Role.admin, "AdminAcct")
    target = _mk(db_session, Role.user, "AcctTarget", manager_id=admin.id)
    login_as(client, admin.id)
    resp = client.get(f"/users/{target.id}/subscription")
    assert resp.status_code == 200
    assert f'action="/users/{target.id}/name"' in resp.text
    assert f'action="/users/{target.id}/role"' not in resp.text  # admin, non superadmin: niente select ruolo
    assert f'action="/users/{target.id}/manager"' in resp.text
    assert f'action="/users/{target.id}/delete"' in resp.text


def test_subscription_detail_hides_account_panel_for_self_view(client, db_session, login_as):
    user = _mk(db_session, Role.user, "SelfAcct")
    login_as(client, user.id)
    resp = client.get(f"/users/{user.id}/subscription")
    assert resp.status_code == 200
    assert f'action="/users/{user.id}/name"' not in resp.text
    assert f'action="/users/{user.id}/manager"' not in resp.text
    assert f'action="/users/{user.id}/delete"' not in resp.text


def test_subscription_detail_superadmin_sees_role_select(client, db_session, login_as):
    superadmin = db_session.exec(select(AppUser).where(AppUser.role == Role.superadmin)).first()
    target = _mk(db_session, Role.user, "RoleTarget")
    login_as(client, superadmin.id)
    resp = client.get(f"/users/{target.id}/subscription")
    assert resp.status_code == 200
    assert f'action="/users/{target.id}/role"' in resp.text


def test_subscription_detail_no_delete_for_inactive_target(client, db_session, login_as):
    admin = _mk(db_session, Role.admin, "AdminInact")
    target = _mk(db_session, Role.user, "InactiveTarget", manager_id=admin.id)
    target.is_active = False
    db_session.add(target)
    db_session.commit()
    login_as(client, admin.id)
    resp = client.get(f"/users/{target.id}/subscription")
    assert resp.status_code == 200
    assert f'action="/users/{target.id}/delete"' not in resp.text


def _expired_sub(db_session, user, slug="bronze"):
    """A paid sub the daily scan has already flipped to `expired`."""
    from datetime import timedelta

    from app.models import SubscriptionStatus, utcnow

    sub = svc.create_subscription(db_session, user, _plan(db_session, slug))
    sub.expiry_at = utcnow() - timedelta(days=3)
    sub.status = SubscriptionStatus.expired
    db_session.add(sub)
    db_session.commit()
    return sub


def test_overdue_sub_stays_visible_and_renewable(client, db_session, login_as):
    admin = _mk(db_session, Role.admin, "AdmOver")
    user = _mk(db_session, Role.user, "Overdue", manager_id=admin.id)
    sub = _expired_sub(db_session, user)
    login_as(client, admin.id)
    html = client.get(f"/users/{user.id}/subscription").text
    assert "No active subscription." not in html
    assert f"/subscriptions/{sub.id}/renew" in html


def test_assign_plan_on_overdue_user_changes_it_instead_of_duplicating(
    client, db_session, login_as
):
    from app.models import Subscription, SubscriptionStatus

    admin = _mk(db_session, Role.admin, "AdmDup")
    user = _mk(db_session, Role.user, "Dup", manager_id=admin.id)
    _expired_sub(db_session, user)
    login_as(client, admin.id)
    resp = client.post(
        f"/users/{user.id}/subscription/plan",
        data={"plan_slug": "gold", "trial_days": "", "periods": "1"},
        follow_redirects=False,
    )
    assert resp.status_code == 303
    db_session.expire_all()
    live = db_session.exec(
        select(Subscription)
        .where(Subscription.user_id == user.id)
        .where(Subscription.status.in_(
            (SubscriptionStatus.active, SubscriptionStatus.expired)))
    ).all()
    assert len(live) == 1


def test_create_subscription_cancels_overdue_one(db_session):
    from app.models import SubscriptionStatus

    user = _mk(db_session, Role.user, "Replace")
    old = _expired_sub(db_session, user)
    svc.create_subscription(db_session, user, _plan(db_session, "gold"))
    db_session.refresh(old)
    assert old.status == SubscriptionStatus.cancelled


def test_set_expiry_on_overdue_sub_reactivates_it(client, db_session, login_as):
    from app.models import SubscriptionStatus

    admin = _mk(db_session, Role.admin, "AdmFix")
    user = _mk(db_session, Role.user, "Fix", manager_id=admin.id)
    sub = _expired_sub(db_session, user)
    login_as(client, admin.id)
    resp = client.post(
        f"/users/{user.id}/subscription/expiry",
        data={"expiry_date": "2099-01-01"},
        follow_redirects=False,
    )
    assert resp.status_code == 303
    db_session.refresh(sub)
    assert sub.status == SubscriptionStatus.active


def test_overdue_user_home_offers_renewal_request(client, db_session, login_as):
    user = _mk(db_session, Role.user, "HomeOver")
    sub = _expired_sub(db_session, user)
    login_as(client, user.id)
    html = client.get("/").text
    assert f"/subscriptions/{sub.id}/request-renewal" in html


def test_manual_suspend_reports_plex_failure(client, db_session, login_as, monkeypatch):
    import app.services.plex_service as plex_service

    monkeypatch.setattr(plex_service, "unshare",
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("503")))
    admin = _mk(db_session, Role.admin, "AdmSusp")
    user = _mk(db_session, Role.user, "SuspFail", manager_id=admin.id)
    user.plex_email = "susp@ex.com"
    db_session.add(user)
    db_session.commit()
    login_as(client, admin.id)
    resp = client.post(f"/users/{user.id}/suspend")
    # Locale-independent: CI compiles the catalogs, so the page is Italian.
    assert "access not suspended" in resp.text or "accesso non sospeso" in resp.text
    db_session.refresh(user)
    assert user.access_suspended is False


def test_double_click_create_renewal_makes_one(client, db_session, login_as):
    mod = _mk(db_session, Role.moderator, "ModDbl")
    user = _mk(db_session, Role.user, "Dbl", manager_id=mod.id)
    sub = svc.create_subscription(db_session, user, _plan(db_session, "bronze"))
    login_as(client, mod.id)
    for _ in range(2):
        client.post(f"/subscriptions/{sub.id}/renew", follow_redirects=False)
    db_session.expire_all()
    pending = db_session.exec(
        select(Renewal)
        .where(Renewal.subscription_id == sub.id)
        .where(Renewal.status == RenewalStatus.pending)
    ).all()
    assert len(pending) == 1


def test_plain_user_cannot_suspend_reactivate_or_grace(client, db_session, login_as):
    me = _mk(db_session, Role.user, "PlainMe")
    other = _mk(db_session, Role.user, "PlainOther")
    login_as(client, me.id)
    for action in ("suspend", "reactivate", "grace"):
        for target in (me, other):
            resp = client.post(f"/users/{target.id}/{action}", follow_redirects=False)
            assert resp.status_code == 403, (action, target.real_name)


# ---- Redesigned detail page (header, stats, tabs, activity) ----

import re


def test_detail_has_tabs_and_panels_without_hidden(client, db_session, login_as):
    admin = _mk(db_session, Role.admin, "TabsAdmin")
    target = _mk(db_session, Role.user, "TabsTarget", manager_id=admin.id)
    svc.create_subscription(db_session, target, _plan(db_session, "bronze"))
    login_as(client, admin.id)

    page = client.get(f"/users/{target.id}/subscription").text
    assert 'role="tablist"' in page
    for tab in ("panoramica", "abbonamento", "accesso", "cronologia"):
        assert f'id="tab-{tab}"' in page
    # Without JS every panel must stay readable: the server never hides one.
    panels = re.findall(r'<section[^>]*role="tabpanel"[^>]*>', page)
    assert len(panels) == 4
    assert not any(re.search(r"\shidden[\s>=]", p) for p in panels)


def test_detail_shows_recent_activity_for_manager(client, db_session, login_as):
    from app.services import audit

    admin = _mk(db_session, Role.admin, "ActAdmin")
    target = _mk(db_session, Role.user, "ActTarget", manager_id=admin.id)
    audit.record(db_session, admin.id, "assign_manager", "app_user", target.id, {"manager_id": admin.id})
    label = audit.list_for_target(db_session, "app_user", target.id)[0]["action"]
    login_as(client, admin.id)

    page = client.get(f"/users/{target.id}/subscription").text
    section = page.split('id="recentActivity"')[1].split("</section>")[0]
    assert label in section


def test_detail_self_view_has_no_activity(client, db_session, login_as):
    user = _mk(db_session, Role.user, "SelfActivity")
    login_as(client, user.id)
    page = client.get(f"/users/{user.id}/subscription").text
    assert 'id="recentActivity"' not in page


def test_detail_admin_self_view_has_no_expiry_override(client, db_session, login_as):
    # can_manage_user lets only the superadmin act on themselves: an admin on
    # their own page must not get a form the route answers with 403.
    admin = _mk(db_session, Role.admin, "SelfAdmin")
    svc.create_subscription(db_session, admin, _plan(db_session, "bronze"))
    login_as(client, admin.id)
    page = client.get(f"/users/{admin.id}/subscription").text
    assert f'action="/users/{admin.id}/subscription/expiry"' not in page


def test_detail_history_is_shown_to_the_users_own_manager(client, db_session, login_as):
    from app.services import audit

    mod = _mk(db_session, Role.moderator, "ActMod")
    target = _mk(db_session, Role.user, "ActModTarget", manager_id=mod.id)
    audit.record(db_session, mod.id, "suspend_access", "app_user", target.id)
    login_as(client, mod.id)
    page = client.get(f"/users/{target.id}/subscription").text
    assert 'id="recentActivity"' in page and 'id="panel-cronologia"' in page
    login_as(client, target.id)
    page = client.get(f"/users/{target.id}/subscription").text
    assert 'id="recentActivity"' not in page and 'id="panel-cronologia"' not in page


def test_detail_tab_links_point_at_panels(client, db_session, login_as):
    # Without JS a tab link must still jump to its section.
    admin = _mk(db_session, Role.admin, "LinkAdmin")
    target = _mk(db_session, Role.user, "LinkTarget", manager_id=admin.id)
    login_as(client, admin.id)
    page = client.get(f"/users/{target.id}/subscription").text
    assert 'href="#panel-panoramica"' in page
    assert 'id="panel-panoramica"' in page


def test_detail_long_handle_can_wrap(client, db_session, login_as):
    admin = _mk(db_session, Role.admin, "HandleAdmin")
    target = AppUser(role=Role.user, real_name="HandleTarget", manager_id=admin.id,
                     plex_username="a" * 60)
    db_session.add(target)
    db_session.commit()
    login_as(client, admin.id)
    page = client.get(f"/users/{target.id}/subscription").text
    assert 'class="font-mono break-all">@' + "a" * 60 in page


def test_detail_italian_wording(client, db_session, login_as):
    admin = _mk(db_session, Role.admin, "WordAdmin")
    target = AppUser(role=Role.user, real_name="WordTarget", manager_id=admin.id,
                     notify_email="w@x.com")
    db_session.add(target)
    db_session.commit()
    login_as(client, admin.id)
    page = client.get(f"/users/{target.id}/subscription?locale=it").text
    assert "Utente dal" in page          # not "Cliente dal": staff have pages too
    channels = page.split("channel-row")[1]
    assert ">On<" in channels             # pairs with "Off"

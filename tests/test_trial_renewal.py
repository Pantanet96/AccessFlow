"""Renewing a trial: convert to a paid plan (classic pending-renewal flow) or
extend the trial by up to TRIAL_MAX_DAYS days."""
from datetime import timedelta

import pytest
from sqlmodel import select

from app.models import (
    AppUser, Plan, Renewal, RenewalStatus, Role, SubscriptionStatus, utcnow,
)
from app.services import subscriptions as svc


def _mk(session, role, name, manager_id=None):
    u = AppUser(role=role, real_name=name, manager_id=manager_id)
    session.add(u)
    session.commit()
    session.refresh(u)
    return u


def _plan(session, slug):
    return session.exec(select(Plan).where(Plan.slug == slug)).one()


def _expired_trial(session, user, days_ago=3):
    """A trial that ran out `days_ago` days ago, already flipped by the scan."""
    trial = _plan(session, "trial")
    sub = svc.create_subscription(
        session, user, trial, trial_days=7,
        start=utcnow() - timedelta(days=7 + days_ago),
    )
    sub.status = SubscriptionStatus.expired
    session.add(sub)
    session.commit()
    return sub


# ---- service: extend_trial ----

def test_extend_expired_trial_counts_from_today(db_session):
    user = _mk(db_session, Role.user, "ExtExp")
    sub = _expired_trial(db_session, user)
    before = utcnow()
    svc.extend_trial(db_session, sub, 10)
    assert sub.status == SubscriptionStatus.active
    assert before + timedelta(days=10) <= sub.expiry_at <= utcnow() + timedelta(days=10)


def test_extend_running_trial_counts_from_expiry(db_session):
    user = _mk(db_session, Role.user, "ExtRun")
    sub = svc.create_subscription(db_session, user, _plan(db_session, "trial"), trial_days=5)
    old = sub.expiry_at
    svc.extend_trial(db_session, sub, 7)
    assert sub.expiry_at == old + timedelta(days=7)


@pytest.mark.parametrize("days", [0, -1, 31])
def test_extend_trial_rejects_out_of_range(db_session, days):
    user = _mk(db_session, Role.user, f"ExtBad{days}")
    sub = _expired_trial(db_session, user)
    with pytest.raises(ValueError):
        svc.extend_trial(db_session, sub, days)


def test_extend_refuses_non_trial(db_session):
    user = _mk(db_session, Role.user, "ExtPaid")
    sub = svc.create_subscription(db_session, user, _plan(db_session, "bronze"))
    with pytest.raises(ValueError):
        svc.extend_trial(db_session, sub, 5)


# ---- service: convert_trial ----

def test_convert_trial_creates_pending_renewal_on_new_plan(db_session):
    user = _mk(db_session, Role.user, "Conv")
    sub = _expired_trial(db_session, user)
    gold = _plan(db_session, "gold")
    renewal = svc.convert_trial(
        db_session, sub, gold, periods=2, actor_id=None, collected_by=None,
    )
    assert sub.plan_id == gold.id
    assert renewal.status == RenewalStatus.pending
    assert renewal.plan_id == gold.id
    assert renewal.periods == 2
    assert renewal.amount_cents == gold.price_cents * 2
    # Paying it is the classic flow: paid time starts today, not at the old
    # trial expiry days ago.
    before = utcnow()
    svc.mark_renewal_paid(db_session, renewal, causale="contanti")
    assert sub.status == SubscriptionStatus.active
    assert sub.expiry_at >= svc.compute_expiry(before, gold, periods=2)


@pytest.mark.parametrize("slug", ["trial", "family_friends"])
def test_convert_trial_refuses_non_paid_target(db_session, slug):
    user = _mk(db_session, Role.user, f"ConvBad{slug}")
    sub = _expired_trial(db_session, user)
    with pytest.raises(ValueError):
        svc.convert_trial(
            db_session, sub, _plan(db_session, slug),
            actor_id=None, collected_by=None,
        )


def test_convert_refuses_non_trial_sub(db_session):
    user = _mk(db_session, Role.user, "ConvPaid")
    sub = svc.create_subscription(db_session, user, _plan(db_session, "bronze"))
    with pytest.raises(ValueError):
        svc.convert_trial(
            db_session, sub, _plan(db_session, "gold"),
            actor_id=None, collected_by=None,
        )


# ---- routes ----

def test_moderator_converts_expired_trial_then_pays(client, db_session, login_as):
    mod = _mk(db_session, Role.moderator, "ModConv")
    user = _mk(db_session, Role.user, "TrialU", manager_id=mod.id)
    user.access_suspended = True
    db_session.add(user)
    db_session.commit()
    sub = _expired_trial(db_session, user)
    login_as(client, mod.id)

    page = client.get(f"/users/{user.id}/subscription").text
    assert f"/subscriptions/{sub.id}/trial/convert" in page
    # A moderator can't hand out free days.
    assert f"/subscriptions/{sub.id}/trial/extend" not in page

    resp = client.post(
        f"/subscriptions/{sub.id}/trial/convert",
        data={"plan_slug": "gold", "periods": "1"},
        follow_redirects=False,
    )
    assert resp.status_code == 303
    db_session.commit()
    r = db_session.exec(select(Renewal).where(Renewal.subscription_id == sub.id)).one()
    assert r.status == RenewalStatus.pending

    resp = client.post(
        f"/renewals/{r.id}/pay", data={"causale": "bonifico"}, follow_redirects=False
    )
    assert resp.status_code == 303
    db_session.refresh(user)
    assert user.access_suspended is False


def test_moderator_cannot_extend_trial(client, db_session, login_as):
    mod = _mk(db_session, Role.moderator, "ModExt")
    user = _mk(db_session, Role.user, "TrialM", manager_id=mod.id)
    sub = _expired_trial(db_session, user)
    login_as(client, mod.id)
    resp = client.post(
        f"/subscriptions/{sub.id}/trial/extend", data={"days": "5"},
        follow_redirects=False,
    )
    assert resp.status_code == 403


def test_moderator_cannot_convert_unassigned_trial(client, db_session, login_as):
    mod = _mk(db_session, Role.moderator, "ModOther")
    user = _mk(db_session, Role.user, "NotMine")
    sub = _expired_trial(db_session, user)
    login_as(client, mod.id)
    resp = client.post(
        f"/subscriptions/{sub.id}/trial/convert",
        data={"plan_slug": "gold", "periods": "1"},
        follow_redirects=False,
    )
    assert resp.status_code == 403


def test_admin_extends_expired_trial_and_reactivates(client, db_session, login_as):
    admin = _mk(db_session, Role.admin, "AdmExt")
    user = _mk(db_session, Role.user, "TrialA", manager_id=admin.id)
    user.access_suspended = True
    db_session.add(user)
    db_session.commit()
    sub = _expired_trial(db_session, user)
    login_as(client, admin.id)

    assert f"/subscriptions/{sub.id}/trial/extend" in client.get(
        f"/users/{user.id}/subscription"
    ).text
    resp = client.post(
        f"/subscriptions/{sub.id}/trial/extend", data={"days": "14"},
        follow_redirects=False,
    )
    assert resp.status_code == 303
    db_session.refresh(sub)
    db_session.refresh(user)
    assert sub.status == SubscriptionStatus.active
    assert sub.expiry_at > utcnow() + timedelta(days=13)
    assert user.access_suspended is False


def test_extend_route_rejects_too_many_days(client, db_session, login_as):
    admin = _mk(db_session, Role.admin, "AdmExt31")
    user = _mk(db_session, Role.user, "Trial31", manager_id=admin.id)
    sub = _expired_trial(db_session, user)
    login_as(client, admin.id)
    resp = client.post(
        f"/subscriptions/{sub.id}/trial/extend", data={"days": "31"},
        follow_redirects=False,
    )
    assert resp.status_code == 400


def test_paid_sub_page_has_no_trial_renewal(client, db_session, login_as):
    admin = _mk(db_session, Role.admin, "AdmPaid")
    user = _mk(db_session, Role.user, "PaidU", manager_id=admin.id)
    sub = svc.create_subscription(db_session, user, _plan(db_session, "bronze"))
    login_as(client, admin.id)
    page = client.get(f"/users/{user.id}/subscription").text
    assert f"/subscriptions/{sub.id}/trial/" not in page

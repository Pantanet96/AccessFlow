"""What the messages say: who to write to, "tomorrow", singular days (1.9.9)."""
import re
from datetime import date

import pytest
from sqlmodel import select

from app.models import AppUser, Plan, Role
from app.services import notification_templates as nt
from app.services import notifications as notif

LOCALES = ["it", "en", "fr", "de", "es", "pt"]
TOMORROW = {"it": "domani", "en": "tomorrow", "fr": "demain", "de": "morgen",
            "es": "mañana", "pt": "amanhã"}
ONE_DAY = {"it": "1 giorno ", "en": "1 day ", "fr": "1 jour ", "de": "1 Tag ",
           "es": "1 día ", "pt": "1 dia "}
EXPIRY = date(2027, 1, 31)


def _user(session, name, role=Role.user, **kw):
    u = AppUser(role=role, real_name=name, plex_email=f"{name.lower()}@ex.com", **kw)
    session.add(u)
    session.commit()
    session.refresh(u)
    return u


def _ctx(session, user, days, trial=False):
    plan = session.exec(select(Plan).where(Plan.slug == "bronze")).one()
    if trial:
        plan.is_trial = True
    return notif._expiry_ctx(session, user, plan, EXPIRY.isoformat(), days)


def test_the_contact_is_the_manager_or_the_superadmin(db_session):
    boss = db_session.exec(select(AppUser).where(AppUser.role == Role.superadmin)).one()
    mgr = _user(db_session, "Matteo", Role.moderator)
    away = _user(db_session, "Away", Role.moderator, is_active=False)

    def contact(**kw):
        u = _user(db_session, f"U{len(kw)}{kw.get('manager_id')}", **kw)
        return _ctx(db_session, u, 3)["contact_name"]

    assert contact(manager_id=mgr.id) == "Matteo"
    assert contact() == contact(manager_id=away.id) == boss.real_name
    # Staff with a subscription of their own are not told to write to themselves.
    mgr.manager_id = mgr.id
    assert _ctx(db_session, mgr, 3)["contact_name"] == boss.real_name


@pytest.mark.parametrize("locale", LOCALES)
@pytest.mark.parametrize("type_, days", [
    ("user_expiry", 3), ("user_overdue", 0), ("user_overdue", -1), ("user_overdue", -9),
    ("user_trial_expiry", 3), ("user_trial_overdue", 0), ("user_trial_overdue", -9)])
def test_messages_name_who_to_write_to(db_session, locale, type_, days):
    mgr = _user(db_session, "Matteo", Role.moderator)
    u = _user(db_session, "Anna", manager_id=mgr.id, grace_days=3)
    ctx = _ctx(db_session, u, days, trial="trial" in type_)
    _, html, text = nt.render_email(db_session, type_, locale, ctx)
    assert "Matteo" in html and "Matteo" in text
    assert "Matteo" in nt.render_telegram(db_session, type_, locale, ctx)


@pytest.mark.parametrize("locale", LOCALES)
@pytest.mark.parametrize("type_", ["user_expiry", "user_trial_expiry"])
def test_the_day_before_says_tomorrow(db_session, locale, type_):
    u = _user(db_session, "Anna")
    for days in (1, 3):
        subject, _, _ = nt.render_email(
            db_session, type_, locale, _ctx(db_session, u, days, trial="trial" in type_))
        assert (TOMORROW[locale] in subject) == (days == 1)
        assert ("3" in subject) == (days == 3) and "(" not in subject


@pytest.mark.parametrize("locale", LOCALES)
@pytest.mark.parametrize("type_", ["user_overdue", "user_trial_overdue"])
def test_the_last_day_of_grace_is_singular(db_session, locale, type_):
    u = _user(db_session, "Anna", grace_days=2)
    ctx = _ctx(db_session, u, -2, trial="trial" in type_)
    assert ctx["grace_left"] == 1
    two = {**ctx, "grace_left": 2}
    assert ONE_DAY[locale] in nt.render_email(db_session, type_, locale, ctx)[2]
    assert ONE_DAY[locale] not in nt.render_email(db_session, type_, locale, two)[2]
    assert ONE_DAY[locale] in nt.render_telegram(db_session, type_, locale, ctx)
    assert ONE_DAY[locale] not in nt.render_telegram(db_session, type_, locale, two)


def test_a_name_is_escaped(db_session):
    mgr = _user(db_session, "<b>M.</b>", Role.moderator)
    u = _user(db_session, "Anna", manager_id=mgr.id)
    ctx = _ctx(db_session, u, 3)
    assert "&lt;b&gt;M." in nt.render_email(db_session, "user_expiry", "it", ctx)[1]
    assert r"M\." in nt.render_telegram(db_session, "user_expiry", "it", ctx)


@pytest.mark.parametrize("locale", LOCALES)
@pytest.mark.parametrize("type_", ["user_trial_expiry", "user_trial_overdue"])
def test_telegram_trial_messages_keep_their_lines(db_session, locale, type_):
    ctx = {**nt.SAMPLE_CTX, "offers": [{"name": "A", "amount_eur": "5"},
                                       {"name": "B", "amount_eur": "9"}]}
    lines = nt.render_telegram(db_session, type_, locale, ctx).splitlines()
    assert len(lines) == 5 and [x[0] for x in lines[2:4]] == ["•", "•"]


def test_no_telegram_default_loses_a_line_break():
    # trim_blocks eats the newline after a tag, unless it is closed with +%}.
    for (type_, part), by_locale in nt.DEFAULTS.items():
        for loc, src in by_locale.items():
            if part == "telegram":
                assert not re.search(r"(?<!\+)%\}\n", src), (type_, loc)

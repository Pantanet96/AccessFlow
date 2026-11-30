from datetime import date, datetime

from app.models import AppUser, Role
from app.services import user_status as us

TODAY = date(2026, 11, 30)


def _dt(y, m, d):
    # Noon UTC: same calendar day in any European timezone.
    return datetime(y, m, d, 12, 0)


def _user(**kw):
    base = {"role": Role.user, "real_name": "X", "is_active": True, "access_suspended": False}
    base.update(kw)
    return AppUser(**base)


def test_expiry_meta_categories():
    soon = us.expiry_meta(_dt(2026, 9, 6), _dt(2026, 12, 6), TODAY)
    assert soon == {"cat": "soon", "days_left": 6, "pct": 7}  # 6*100/91 = 6.59
    assert us.expiry_meta(_dt(2026, 12, 1), _dt(2027, 3, 18), TODAY)["cat"] == "later"
    expired = us.expiry_meta(_dt(2026, 8, 4), _dt(2026, 11, 4), TODAY)
    assert expired["cat"] == "expired"
    assert expired["pct"] == 0
    assert us.expiry_meta(_dt(2026, 1, 1), None, TODAY) == {
        "cat": "unlimited", "days_left": None, "pct": 100,
    }


def test_expiry_meta_zero_or_negative_duration():
    same = us.expiry_meta(_dt(2026, 12, 5), _dt(2026, 12, 5), TODAY)
    assert same["pct"] == 0
    backwards = us.expiry_meta(_dt(2027, 1, 1), _dt(2026, 12, 5), TODAY)
    assert backwards["pct"] == 0
    assert us.expiry_meta(None, _dt(2026, 12, 5), TODAY)["pct"] == 0


def test_user_state_precedence():
    active = {"_active": True, "cat": "later"}
    assert us.user_state(_user(is_active=False, access_suspended=True), active) == "off"
    assert us.user_state(_user(access_suspended=True), active) == "suspended"
    assert us.user_state(_user(), {"_active": False, "cat": "later"}) == "expired"
    assert us.user_state(_user(), {"_active": True, "cat": "expired"}) == "expired"
    assert us.user_state(_user(), {"_active": True, "cat": "soon"}) == "soon"
    assert us.user_state(_user(), active) == "active"
    assert us.user_state(_user(), {"_active": True, "cat": "unlimited"}) == "active"
    assert us.user_state(_user(role=Role.admin), None) == "staff"
    assert us.user_state(_user(), None) == "none"


def test_kpi_counts():
    states = ["active", "soon", "expired", "suspended", "off", "staff", "none"]
    roles = [Role.user] * 5 + [Role.admin, Role.user]
    assert us.kpi_counts(states, roles) == {
        "total": 7, "active": 1, "soon": 1, "attention": 2, "clients": 6, "staff": 1,
    }


def test_initials():
    assert us.initials("Casey Brooks") == "CB"
    assert us.initials("Admin") == "A"
    assert us.initials("  jamie   fox ") == "JF"
    assert us.initials("") == "?"
    assert us.initials(None) == "?"


def test_avatar_tone_is_stable():
    assert us.avatar_tone(7) == us.avatar_tone(7)
    assert us.avatar_tone(7) in us.AVATAR_TONES
    assert len({us.avatar_tone(i) for i in range(6)}) == 6


def test_state_badge_covers_every_state():
    for s in ("off", "suspended", "expired", "soon", "active", "staff", "none"):
        assert us.STATE_BADGE[s].startswith("badge--")

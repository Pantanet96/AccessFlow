def test_italian_translation_renders(client):
    resp = client.get("/?locale=it")
    assert resp.status_code == 200
    # "Sign in" -> "Accedi" when the Italian catalog is compiled.
    assert "Accedi" in resp.text


def test_english_default(client):
    resp = client.get("/?locale=en")
    assert resp.status_code == 200
    assert "Sign in" in resp.text


def test_dynamic_labels_are_in_the_italian_catalog():
    """Labels stored first and translated later -- audit actions, notification
    types, the enum values templates render as `_(value|capitalize)` -- are
    invisible to `pybabel extract` unless the literal is marked with N_ at its
    definition. Without that they silently fall back to English forever, which
    is exactly what this asserts against."""
    from app.i18n import STATUS_LABELS, _load
    from app.services.audit import _ACTION_LABELS, _NTYPE_LABELS

    it = _load("it")
    missing = [
        source
        for source in (
            *_ACTION_LABELS.values(),
            *_NTYPE_LABELS.values(),
            *STATUS_LABELS,
        )
        if it.gettext(source) == source
    ]
    assert not missing, f"untranslated in it: {missing}"


def test_audit_action_renders_in_italian(client, db_session, login_as):
    from sqlmodel import select

    from app.models import AppUser, Role
    from app.services import audit

    admin = db_session.exec(
        select(AppUser).where(AppUser.role == Role.superadmin)
    ).one()
    audit.record(db_session, admin.id, "create_invite", "invite", 1, {"email": "a@b.it"})
    login_as(client, admin.id)
    resp = client.get("/audit?locale=it")
    assert resp.status_code == 200
    assert "ha creato un invito" in resp.text
    assert "created an invite" not in resp.text


def _language_url(page):
    import html
    import re

    return html.unescape(re.search(r'data-url="([^"]*)"', page.text)[1])


def test_language_menu_on_a_page_that_answers_a_form(client, db_session, login_as):
    """Those addresses only take POST: the menu used to open them, a bare 405."""
    from sqlmodel import select

    from app.models import AppUser, Role

    admin = db_session.exec(select(AppUser).where(AppUser.role == Role.superadmin)).one()
    login_as(client, admin.id)
    saved = {"tpl_type": "user_expiry", "part": "email_subject", "locale": "it", "text": "x"}
    for path, data, expected in (
        ("/settings/telegram/test", {}, "/settings?group=telegram&locale="),
        ("/settings/templates/save", saved, "/settings/templates?locale="),
        ("/settings/smtp", {"smtp_port": "boh"}, "/settings?group=email&locale="),
        ("/profile/password", {"current_password": "no", "new_password": "no", "confirm_password": "no"},
         "/profile?locale="),
    ):
        page = client.post(path, data=data)
        assert "<select" in page.text, path
        url = _language_url(page)
        assert url == expected
        german = client.get(url + "de")
        assert german.status_code == 200 and '<html lang="de"' in german.text, path


def test_language_menu_keeps_the_page_and_its_filters(client, db_session, login_as):
    from sqlmodel import select

    from app.models import AppUser, Role

    admin = db_session.exec(select(AppUser).where(AppUser.role == Role.superadmin)).one()
    login_as(client, admin.id)
    page = client.get("/reports?month=2026-06&locale=it")
    assert _language_url(page) == "/reports?month=2026-06&locale="


def test_no_language_menu_next_to_a_secret_shown_once(client, db_session, login_as):
    from sqlmodel import select

    from app.models import AppUser, Role

    admin = db_session.exec(select(AppUser).where(AppUser.role == Role.superadmin)).one()
    login_as(client, admin.id)
    page = client.post("/settings/rotate-key", data={"new_secret": ""})
    assert "APP_SECRET_KEY=" in page.text and "data-url=" not in page.text


def test_paid_plan_and_paid_renewal_are_different_words():
    from app import i18n

    i18n.set_current_locale("it")
    try:
        assert i18n.pgettext("plan type", "Paid") == "A pagamento"
        assert i18n.gettext("Paid") == "Pagato"
        i18n.set_current_locale("en")
        assert i18n.pgettext("plan type", "Paid") == "Paid"
    finally:
        i18n._current_locale.set(None)

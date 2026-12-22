"""Profile: each tab saves its own fields only."""
import pytest

from app.models import AppUser, Role


@pytest.fixture
def ada(client, db_session, login_as):
    u = AppUser(role=Role.moderator, real_name="Ada", plex_email="ada@ex.com", locale="fr",
                notify_email="a@ex.com", telegram_id="123", notify_via_email=False,
                notify_via_telegram=True, digest_enabled=True, digest_weekday=4)
    db_session.add(u)
    db_session.commit()
    login_as(client, u.id)
    return u


def _save(client, session, **data):
    r = client.post("/profile", data=data, follow_redirects=False)
    session.expire_all()
    return r.headers["location"]


def test_account_tab_leaves_the_notifications_alone(client, db_session, ada):
    where = _save(client, db_session, section="account", real_name="Ada B", locale="de")
    assert where == "/profile?saved=1#account"
    assert (ada.real_name, ada.locale) == ("Ada B", "de")
    assert (ada.notify_email, ada.telegram_id, ada.notify_via_email, ada.notify_via_telegram,
            ada.digest_enabled, ada.digest_weekday) == ("a@ex.com", "123", False, True, True, 4)


def test_notifications_tab_leaves_the_account_alone(client, db_session, ada):
    where = _save(client, db_session, section="notifiche", notify_email="", telegram_id="",
                  telegram_was="123", notify_via_email="on", digest_weekday="1")
    assert where == "/profile?saved=1#notifiche"
    assert (ada.real_name, ada.locale) == ("Ada", "fr")
    assert (ada.notify_email or None, ada.telegram_id or None) == (None, None)
    assert (ada.notify_via_email, ada.notify_via_telegram, ada.digest_enabled,
            ada.digest_weekday) == (True, False, False, 1)


def test_a_page_opened_before_linking_does_not_unlink(client, db_session, ada):
    # Opened with no ID, linked from the bot, then saved from the old page.
    _save(client, db_session, section="notifiche", telegram_id="", telegram_was="",
          notify_via_telegram="on")
    assert ada.telegram_id == "123"


def test_wrong_telegram_id_is_reported(client, db_session, ada):
    where = _save(client, db_session, section="notifiche", telegram_id="@ada", telegram_was="123")
    assert where == "/profile?tg=invalid#notifiche" and ada.telegram_id == "123"
    client.cookies.set("locale", "it")
    page = client.get("/profile?tg=invalid").text
    assert "solo di cifre" in page and 'data-start="notifiche"' in page


def test_security_tab_only_with_a_password(client, db_session, ada):
    page = client.get("/profile").text
    assert "panel-sicurezza" not in page and 'data-start=""' in page
    from app.security import hash_password

    ada.password_hash = hash_password("una-password-lunga")
    db_session.add(ada)
    db_session.commit()
    assert "panel-sicurezza" in client.get("/profile").text
    r = client.post("/profile/password", data={
        "current_password": "no", "new_password": "x", "confirm_password": "x"})
    assert 'data-start="sicurezza"' in r.text

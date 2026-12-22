"""The instance's own name and logo (Settings > Appearance)."""
import struct
import zlib

import pytest
from sqlmodel import select

from app import branding
from app.models import AppUser, AuditLog, Role
from app.services import mail_service, notification_templates as nt, push, settings_store


def _png(side=512, colour=b"\x10\x20\x30"):
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    rows = (b"\0" + colour * side) * side
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", side, side, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


@pytest.fixture(autouse=True)
def _back_to_the_original(db_session):
    yield  # other tests open pages without resetting the database
    settings_store.delete_value(db_session, "app_name")
    settings_store.delete_value(db_session, "smtp_from_name")
    branding.delete_images(db_session)


@pytest.fixture
def admin(client, db_session, login_as):
    user = db_session.exec(select(AppUser).where(AppUser.role == Role.superadmin)).one()
    login_as(client, user.id)
    return user


def _save(client, name="", logo=None, icon=None):
    files = {k: (f"{k}.png", v, "image/png") for k, v in (("logo", logo), ("icon", icon)) if v}
    return client.post("/settings/brand", data={"app_name": name}, files=files or None,
                       follow_redirects=False)


def test_nothing_changes_until_it_is_customized(client, db_session):
    page = client.get("/login").text
    assert "AccessFlow" in page and "/brand/" not in page
    assert client.get("/brand/logo.png").status_code == 404
    assert branding.branded("Apri AccessFlow") == "Apri AccessFlow"


def test_name_shows_everywhere_people_read_it(client, db_session, admin):
    assert _save(client, "  Casa &  Rossi ").headers["location"] == "/settings?group=aspetto"
    home = client.get("/?tutorial=1&locale=it").text
    assert "<title>Casa &amp; Rossi</title>" in home
    assert 'apple-mobile-web-app-title" content="Casa &amp; Rossi"' in home
    assert "Casa &amp; Rossi centralizza" in home  # the tutorial
    manifest = client.get("/manifest.webmanifest").json()
    assert manifest["name"] == manifest["short_name"] == "Casa & Rossi"
    assert nt._brand() == "Casa & Rossi"
    mail = mail_service._build({"from_addr": "a@b.it"}, "c@d.it", "x", "y", None)
    assert mail["From"] == '"Casa & Rossi" <a@b.it>' or "Casa & Rossi" in str(mail["From"])
    # The software keeps its name in the footer.
    assert "<small>AccessFlow" in home


def test_sender_name_wins_in_emails(client, db_session, admin):
    _save(client, "Casa Rossi")
    settings_store.set_value(db_session, "smtp_from_name", "Plex di Mario")
    assert nt._brand() == "Plex di Mario"


@pytest.mark.parametrize("name", ["", "   ", "AccessFlow"])
def test_empty_name_goes_back_to_the_original(client, db_session, admin, name):
    _save(client, "Casa Rossi")
    _save(client, name)
    assert branding.custom_name() == ""
    assert branding.app_name() == "AccessFlow"


def test_name_is_one_short_line_without_markup():
    assert branding.clean_name("a\nb\t<i>c</i>") == "abic/i"
    assert len(branding.clean_name("x" * 99)) == branding.MAX_NAME


@pytest.mark.parametrize("name, text, expected", [
    ("Casa", "Identifiant Telegram d'AccessFlow.", "Identifiant Telegram de Casa."),
    ("Olimpo", "Identifiant Telegram d'AccessFlow.", "Identifiant Telegram d'Olimpo."),
    ("Casa", "collegate ad AccessFlow.", "collegate a Casa."),
    ("Atlante", "collegate ad AccessFlow.", "collegate ad Atlante."),
    (r"A\1", "Apri AccessFlow", r"Apri A\1"),
])
def test_name_fits_the_sentence(db_session, name, text, expected):
    settings_store.set_value(db_session, "app_name", name)
    assert branding.branded(text) == expected


def test_logo_is_public_cached_and_used(client, db_session, admin):
    logo, icon = _png(), _png(colour=b"\xff\0\0")
    assert _save(client, "", logo, icon).status_code == 303
    client.cookies.clear()
    page = client.get("/login").text
    url = branding.image_url("logo")
    assert f'<link rel="icon" type="image/png" href="{url}">' in page
    assert f'<link rel="apple-touch-icon" href="{branding.image_url("icon")}">' in page
    resp = client.get(url)
    assert resp.content == logo and resp.headers["content-type"] == "image/png"
    assert "immutable" in resp.headers["cache-control"]
    assert client.get("/brand/logo.png?v=old").headers["cache-control"] == "no-cache"
    icons = client.get("/manifest.webmanifest").json()["icons"]
    assert {i["purpose"]: client.get(i["src"]).content for i in icons} == {"any": logo, "maskable": icon}
    assert client.get("/brand/app_name.png").status_code == 404


def test_changing_the_name_keeps_the_logo_and_removing_it_keeps_the_name(client, db_session, admin):
    _save(client, "Uno", _png(), _png())
    _save(client, "Due")
    assert branding.image("logo")
    client.post("/settings/brand/remove-logo")
    assert branding.image("logo") is None and branding.image("icon") is None
    assert branding.app_name() == "Due"
    assert db_session.exec(select(AuditLog).where(AuditLog.action == "settings_brand")).all()


@pytest.mark.parametrize("logo, icon", [
    (b"<svg onload='alert(1)'/>", b"<svg/>"), (_png(256), _png()), (_png(), None),
    (_png()[:-20], _png()), (_png() + b"x" * branding.MAX_IMAGE_BYTES, _png()),
])
def test_anything_but_the_two_expected_pngs_is_refused(client, db_session, admin, logo, icon):
    resp = _save(client, "Nuovo", logo, icon)
    assert resp.status_code == 400
    assert 'value="Nuovo"' in resp.text  # what was typed is still there
    assert branding.image("logo") is None and branding.custom_name() == ""


def test_only_the_superadmin_can_change_it(client, db_session, login_as):
    user = AppUser(role=Role.admin, real_name="Ada")
    db_session.add(user)
    db_session.commit()
    login_as(client, user.id)
    assert _save(client, "Mio").status_code == 403
    assert client.post("/settings/brand/remove-logo").status_code == 403
    assert branding.custom_name() == ""


def test_push_carries_the_icon(client, db_session, admin, monkeypatch):
    sent = {}
    monkeypatch.setattr(push, "_current_key", lambda s: (None, b""))
    monkeypatch.setattr(push, "service_name", lambda e: "fcm")

    def encrypt(body, **kw):
        sent["body"] = body.decode()
        raise RuntimeError("enough")
    monkeypatch.setattr(push.http_ece, "encrypt", encrypt)
    monkeypatch.setattr(push, "_unb64", lambda v: b"")
    from app.models import PushDevice

    device = PushDevice(user_id=admin.id, endpoint="https://x", p256dh="", auth="")
    for expected in (False, True):
        with pytest.raises(RuntimeError):
            push.send_to_device(db_session, device, {"title": "t"})
        assert ("/brand/icon.png" in sent["body"]) is expected
        _save(client, "", _png(), _png())

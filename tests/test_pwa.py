"""Installable as an app: web app manifest, icons and the head tags."""
from pathlib import Path

import pytest

from app import runtime_config
from app.services import settings_store

ICONS = Path(__file__).resolve().parents[1] / "app" / "static" / "icons"


def test_manifest_is_public_and_installable(client):
    resp = client.get("/manifest.webmanifest")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("application/manifest+json")
    m = resp.json()
    assert m["name"] and m["short_name"]
    assert m["start_url"] == "/" and m["display"] == "standalone"
    sizes = {i["sizes"] for i in m["icons"] if i["purpose"] == "any"}
    assert {"192x192", "512x512"} <= sizes
    assert any(i["purpose"] == "maskable" for i in m["icons"])


def test_manifest_icons_are_served(client):
    for icon in client.get("/manifest.webmanifest").json()["icons"]:
        r = client.get(icon["src"])
        assert r.status_code == 200
        assert r.headers["content-type"] == "image/png"
        w, h = icon["sizes"].split("x")
        # PNG IHDR: width/height big-endian at bytes 16..24
        assert int.from_bytes(r.content[16:20], "big") == int(w)
        assert int.from_bytes(r.content[20:24], "big") == int(h)


def test_apple_touch_icon_exists():
    assert (ICONS / "apple-touch-icon.png").is_file()


def test_pages_link_the_manifest_and_ios_tags(client):
    page = client.get("/login").text
    assert 'rel="manifest" href="/manifest.webmanifest"' in page
    assert 'name="theme-color"' in page
    assert "apple-touch-icon.png" in page
    assert 'name="apple-mobile-web-app-capable" content="yes"' in page


def test_every_theme_has_a_bar_colour():
    assert set(runtime_config.COLOR_THEMES) <= set(runtime_config.THEME_BACKGROUNDS)


@pytest.mark.parametrize("theme", runtime_config.COLOR_THEMES)
def test_bar_colour_follows_the_theme(client, db_session, theme):
    settings_store.set_value(db_session, "color_theme", theme)
    try:
        colour = runtime_config.THEME_BACKGROUNDS[theme]
        assert client.get("/manifest.webmanifest").json()["theme_color"] == colour
        assert f'name="theme-color" content="{colour}"' in client.get("/login").text
    finally:
        settings_store.delete_value(db_session, "color_theme")


# ---- install nudges: home banner + profile section ----

def _user(db_session, role):
    from app.models import AppUser, Role
    u = AppUser(role=getattr(Role, role), real_name=f"Pwa{role}")
    db_session.add(u)
    db_session.commit()
    db_session.refresh(u)
    return u


def test_install_script_is_served_and_loaded(client):
    r = client.get("/static/pwa.js")
    assert r.status_code == 200
    assert "beforeinstallprompt" in r.text
    assert "/static/pwa.js" in client.get("/login").text


@pytest.mark.parametrize("role", ["user", "admin"])
def test_home_has_a_hidden_dismissable_banner(client, db_session, login_as, role):
    login_as(client, _user(db_session, role).id)
    page = client.get("/").text
    # Starts hidden: pwa.js reveals it only when installable and not dismissed.
    assert "<div data-pwa-banner hidden>" in page
    assert "data-pwa-install" in page and "data-pwa-dismiss" in page


def test_profile_has_the_install_section(client, db_session, login_as):
    login_as(client, _user(db_session, "user").id)
    page = client.get("/profile").text
    for variant in ("prompt", "ios", "other", "installed"):
        assert f'data-pwa="{variant}" hidden' in page


def test_install_texts_are_translated(client, db_session, login_as):
    login_as(client, _user(db_session, "user").id)
    client.cookies.set("locale", "it")
    assert "Installa l&#39;app" in client.get("/profile").text

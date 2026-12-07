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

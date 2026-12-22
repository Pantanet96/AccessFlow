"""Every language is complete and carries the same placeholders as English."""
import asyncio
import re
from collections import Counter
from types import SimpleNamespace

import pytest
from babel.messages.pofile import read_po
from jinja2 import meta

from app.i18n import _TRANS_DIR, LANGUAGES, LOCALES, detect_locale, translate
from app.models import AppUser, Role
from app.services import broadcast
from app.services import notification_templates as nt

TRANSLATED = [loc for loc in LOCALES if loc != "en"]
_PLACEHOLDER = re.compile(r"%\(\w+\)[sd]|%[sd]|\{\w+\}")


@pytest.mark.parametrize("locale", TRANSLATED)
def test_catalog_is_complete_and_keeps_the_placeholders(locale):
    with (_TRANS_DIR / locale / "LC_MESSAGES" / "messages.po").open("rb") as f:
        catalog = read_po(f)
    messages = [m for m in catalog if m.id]
    assert len(messages) > 800
    assert [m.id for m in messages if not m.string or m.fuzzy] == []
    wrong = [m.id for m in messages
             if Counter(_PLACEHOLDER.findall(m.id)) != Counter(_PLACEHOLDER.findall(m.string))]
    assert wrong == []


@pytest.mark.parametrize("locale", LOCALES)
def test_message_templates_use_the_same_variables_as_english(locale):
    for key, by_locale in nt.DEFAULTS.items():
        used = {
            loc: meta.find_undeclared_variables(nt._env.parse(by_locale[loc]))
            for loc in ("en", locale)
        }
        assert used[locale] == used["en"], (key, locale)


@pytest.mark.parametrize("locale", LOCALES)
def test_fixed_texts_exist_in_every_language(locale):
    assert locale in nt._LAYOUT_STRINGS
    assert len(nt._MONTHS[locale]) == 12
    assert locale in broadcast._EMAIL_SUBJECT


@pytest.mark.parametrize("header, expected", [
    ("pt-BR,pt;q=0.9,en;q=0.8", "pt"),
    ("de-AT", "de"),
    ("nl,fr;q=0.5", "fr"),
])
def test_browser_language_is_detected(header, expected):
    request = SimpleNamespace(query_params={}, cookies={}, headers={"accept-language": header})
    assert detect_locale(request) == expected


def test_profile_offers_and_saves_every_language(client, db_session, login_as):
    user = AppUser(role=Role.user, real_name="Ana", plex_email="ana@example.com")
    db_session.add(user)
    db_session.commit()
    login_as(client, user.id)
    page = client.get("/profile").text
    for code, name in LANGUAGES.items():
        assert page.count(f'<option value="{code}"') == 2, name  # top bar and profile
    client.post("/profile", data={"real_name": "Ana", "locale": "pt"})
    db_session.refresh(user)
    assert user.locale == "pt"


def test_template_editor_shows_one_language_at_a_time(client, db_session, login_as):
    from sqlmodel import select

    admin = db_session.exec(select(AppUser).where(AppUser.role == Role.superadmin)).one()
    login_as(client, admin.id)
    page = client.get("/settings/templates?lang=de").text
    assert "Dein Abo {{ plan_name }}" in page
    assert "Il tuo abbonamento {{ plan_name }}" not in page
    form = {"tpl_type": "user_expiry", "part": "email_subject", "locale": "de"}
    page = client.post("/settings/templates/save", data={**form, "text": "ANGEPASST"}).text
    assert "ANGEPASST" in page and "Il tuo abbonamento {{ plan_name }}" not in page
    ctx = nt.SAMPLE_CTX
    assert nt.render_part(db_session, "user_expiry", "email_subject", "de", ctx) == "ANGEPASST"
    resp = client.post("/settings/templates/reset", data=form, follow_redirects=False)
    assert resp.headers["location"] == "/settings/templates?lang=de"
    assert "ANGEPASST" not in nt.render_part(
        db_session, "user_expiry", "email_subject", "de", ctx)


def test_bot_answers_in_the_senders_language(db_session, monkeypatch):
    from app.bot import handlers

    said = []

    async def reply_text(text):
        said.append(text)

    def start(language_code, chat_id):
        update = SimpleNamespace(
            effective_chat=SimpleNamespace(id=chat_id, type="private"),
            effective_message=SimpleNamespace(reply_text=reply_text),
            effective_user=SimpleNamespace(language_code=language_code),
        )
        asyncio.run(handlers.start_command(update, SimpleNamespace(args=[])))
        return said[-1]

    monkeypatch.setattr(handlers, "engine", db_session.get_bind())
    db_session.add(AppUser(role=Role.user, real_name="Jean", telegram_id="77", locale="fr"))
    db_session.commit()
    assert start("de", 77) == "✅ Déjà connecté en tant que Jean."
    assert start("es-MX", 78).startswith("Abre AccessFlow")
    assert start(None, 79).startswith("Apri AccessFlow")


def test_unlimited_in_the_welcome_message():
    assert translate("Unlimited", "it").lower() == "illimitato"
    assert translate("Unlimited", "fr").lower() == "illimité"


@pytest.mark.parametrize("locale", LOCALES)
def test_telegram_messages_keep_their_line_breaks(db_session, locale):
    """Jinja's trim_blocks eats the newline after a block tag unless told not to."""
    request = nt.render_telegram(db_session, "manager_renewal_request", locale, nt.SAMPLE_CTX)
    welcome = nt.render_telegram(db_session, "welcome", locale, nt.SAMPLE_CTX)
    assert len(request.splitlines()) == 3
    assert len(welcome.splitlines()) == 2


_ISO = re.compile(r"\d{4}\\?-\d{2}\\?-\d{2}")


@pytest.mark.parametrize("locale", [loc for loc in LOCALES if loc != "en"])
def test_no_message_shows_an_iso_date(db_session, locale):
    for type_ in nt.TYPES:
        shown = list(nt.render_email(db_session, type_, locale, nt.SAMPLE_CTX))
        if type_ != "invite":
            shown.append(nt.render_telegram(db_session, type_, locale, nt.SAMPLE_CTX))
        assert not _ISO.search("\n".join(shown)), type_


def test_customized_templates_get_localized_dates_too():
    source = '{{ d }} {{ d|tg }} {{ d|longdate }} {{ facts("Scade", d) }}'
    out = nt._env.from_string(source).render(_locale="it", d="2026-07-22")
    assert out.startswith("22-07-2026 22\\-07\\-2026 22 luglio 2026 ")
    assert "2026-07-22" not in out


def test_pages_show_no_iso_date(client, db_session, login_as):
    """Everything outside tags: form fields and data attributes stay ISO."""
    from datetime import timedelta

    from sqlmodel import select

    from app.models import Plan, Subscription, utcnow
    from app.services import audit

    admin = db_session.exec(select(AppUser).where(AppUser.role == Role.superadmin)).one()
    user = AppUser(role=Role.user, real_name="Ana", plex_email="ana@example.com",
                   manager_id=admin.id)
    db_session.add(user)
    db_session.commit()
    plan = db_session.exec(select(Plan).where(Plan.is_paid)).first()
    db_session.add(Subscription(user_id=user.id, plan_id=plan.id, start_at=utcnow(),
                                expiry_at=utcnow() + timedelta(days=5)))
    db_session.commit()
    audit.record(db_session, admin.id, "set_expiry", "app_user", user.id,
                 {"expiry": "2027-03-15"})
    login_as(client, admin.id)
    client.cookies.set("locale", "it")
    for path in ("/", "/users", "/requests", "/reports", "/invites", "/audit",
                 f"/users/{user.id}/subscription", "/settings?group=sistema",
                 "/settings?group=jobs", "/profile"):
        page = client.get(path)
        assert page.status_code == 200, path
        text = re.sub(r"<script.*?</script>|<[^>]*>", " ", page.text, flags=re.S)
        assert not _ISO.search(text), path
    detail = client.get(f"/users/{user.id}/subscription").text
    assert re.search(r'name="expiry_date" required value="\d{4}-\d{2}-\d{2}"', detail)
    assert "15-03-2027" in client.get("/audit").text

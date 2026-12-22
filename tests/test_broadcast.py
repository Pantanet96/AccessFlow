"""Broadcast: filters, confirmation page, single send, banner audience."""
import re
from datetime import timedelta

import pytest
from sqlmodel import select

from app.models import (
    AppUser, Broadcast, Plan, Role, Subscription, SubscriptionStatus, utcnow,
)
from app.services import broadcast as svc
from app.services import mail_service, telegram_service
from app.templating import _active_broadcast


@pytest.fixture
def outbox(monkeypatch):
    out = []
    monkeypatch.setattr(mail_service, "send_email",
                        lambda to, subject, body, html=None, **k: out.append(to) or True)
    monkeypatch.setattr(telegram_service, "send_message",
                        lambda chat, text, **k: out.append(chat) or True)
    return out


@pytest.fixture
def people(client, db_session, login_as):
    """admin (logged in), a manager, and four users in different situations."""
    def mk(name, role=Role.user, **kw):
        u = AppUser(role=role, real_name=name, **kw)
        db_session.add(u)
        db_session.commit()
        return u

    def sub(user, slug, days):
        plan = db_session.exec(select(Plan).where(Plan.slug == slug)).one()
        db_session.add(Subscription(
            user_id=user.id, plan_id=plan.id, expiry_at=utcnow() + timedelta(days=days),
            status=SubscriptionStatus.active if days > 0 else SubscriptionStatus.expired))
        db_session.commit()

    p = {"admin": mk("Caster", Role.admin), "mgr": mk("Mgr", Role.moderator)}
    p["anna"] = mk("Anna", notify_email="anna@ex.com", manager_id=p["mgr"].id)
    p["bruno"] = mk("Bruno", telegram_id="222")
    p["carla"] = mk("Carla", notify_email="carla@ex.com", manager_id=p["mgr"].id)
    p["dino"] = mk("Dino")
    mk("Gone", notify_email="gone@ex.com", is_active=False)
    sub(p["anna"], "bronze", 60)
    sub(p["bruno"], "gold", 60)
    sub(p["carla"], "gold", -3)
    login_as(client, p["admin"].id)
    return p


def _names(session, **kw):
    return [u.real_name for u in svc.recipients(session, svc.Audience(**kw))
            if u.role == Role.user]


def _hidden(html):
    fields = {}
    for name, value in re.findall(r'<input type="hidden" name="(\w+)" value="([^"]*)"', html):
        fields.setdefault(name, []).append(value)
    return {k: v for k, v in fields.items() if k not in ("id", "next")}


def test_filters_combine(db_session, people):
    gold = db_session.exec(select(Plan.id).where(Plan.slug == "gold")).one()
    mgr = people["mgr"].id
    assert _names(db_session) == ["Anna", "Bruno", "Carla", "Dino"]
    assert _names(db_session, plans=[gold]) == ["Bruno", "Carla"]
    assert _names(db_session, plans=[gold], managers=[mgr]) == ["Carla"]
    assert _names(db_session, managers=[0]) == ["Bruno", "Dino"]
    assert _names(db_session, states=["active", "expired"]) == ["Anna", "Bruno", "Carla"]
    assert _names(db_session, states=["none"]) == ["Dino"]
    assert _names(db_session, roles=[Role.moderator]) == []


def test_preview_sends_nothing_then_confirm_sends_once(client, db_session, people, outbox):
    page = client.post("/broadcast", data={
        "message": "Ciao\r\n<b>tutti</b>", "manager": str(people["mgr"].id)}).text
    assert outbox == [] and db_session.exec(select(Broadcast)).all() == []
    assert "Destinatari: 2" in page and "Anna" in page and "Bruno" not in page
    assert "&lt;b&gt;tutti" in page

    form = {**_hidden(page), "step": "send", "message": "Ciao\r\n<b>tutti</b>"}
    done = client.post("/broadcast", data=form).text
    assert sorted(outbox) == ["anna@ex.com", "carla@ex.com"]
    assert "2 messaggi inviati" in done
    again = client.post("/broadcast", data=form).text
    assert "già stato inviato" in again and len(outbox) == 2
    db_session.expire_all()
    assert db_session.exec(select(Broadcast)).one().message == "Ciao\n<b>tutti</b>"


def test_send_without_a_confirmation_page_only_previews(client, db_session, people, outbox):
    page = client.post("/broadcast", data={"message": "x", "step": "send"}).text
    assert outbox == [] and "Conferma la comunicazione" in page


def test_recipients_changed_after_the_preview_asks_again(client, db_session, people, outbox):
    page = client.post("/broadcast", data={"message": "x", "state": "none"}).text
    db_session.add(AppUser(role=Role.user, real_name="Nuovo", notify_email="n@ex.com"))
    db_session.commit()
    page = client.post("/broadcast", data={**_hidden(page), "step": "send"}).text
    assert outbox == [] and "destinatari sono cambiati" in page and "Nuovo" in page
    client.post("/broadcast", data={**_hidden(page), "step": "send"})
    assert outbox == ["n@ex.com"]


@pytest.mark.parametrize("data,text", [
    ({"message": "   "}, "Scrivi prima un messaggio"),
    ({"message": "x" * 4001}, "troppo lungo"),
    ({"message": "x", "state": "suspended"}, "Nessuno corrisponde"),
])
def test_refused_messages(client, db_session, people, outbox, data, text):
    assert text in client.post("/broadcast", data=data).text
    assert db_session.exec(select(Broadcast)).all() == []


def test_back_to_editing_keeps_text_and_filters(client, db_session, people):
    page = client.post("/broadcast", data={
        "message": "Bozza", "state": "expired", "step": "edit"}).text
    assert ">Bozza</textarea>" in page
    assert re.search(r'name="state" value="expired" checked', page)


def test_banner_only_for_the_chosen_recipients(db_session, people, outbox):
    svc.broadcast(db_session, "solo scaduti", audience=svc.Audience(states=["expired"]))
    assert _active_broadcast(people["carla"]) is not None
    for other in ("anna", "bruno", "dino", "admin"):
        assert _active_broadcast(people[other]) is None


def test_banner_ids_match_whole_numbers(db_session, people):
    db_session.add(Broadcast(message="x", recipient_ids=f",1{people['anna'].id},"))
    db_session.commit()
    assert _active_broadcast(people["anna"]) is None


def test_failures_are_counted(client, db_session, people, monkeypatch):
    def down(*a, **k):
        raise OSError("smtp down")

    monkeypatch.setattr(mail_service, "send_email", down)
    page = client.post("/broadcast", data={"message": "x", "state": "expired"}).text
    done = client.post("/broadcast", data={**_hidden(page), "step": "send"}).text
    assert "0 messaggi inviati" in done and "1 messaggi non consegnati" in done


# ---- the email ----

def test_email_has_the_layout_of_the_others(client, db_session, people, monkeypatch):
    from app import runtime_config
    from app.services import settings_store

    sent = {}
    monkeypatch.setattr(mail_service, "send_email",
                        lambda to, subject, body, html=None, **k: sent.update({to: (body, html, k)}) or True)
    settings_store.set_value(db_session, "public_base_url", "https://casa.example.com")
    settings_store.set_value(db_session, "color_theme", "neon")
    try:
        svc.broadcast(db_session, "Server fermo domani.\n\nTorna alle 18:\nhttps://stato.example.com.",
                      audience=svc.Audience(roles=[Role.user]))
        text, html, extra = sent["anna@ex.com"]
        assert html.lstrip().startswith("<!DOCTYPE") and "#9C009C" in html  # the theme's colour
        assert "<p>Server fermo domani.</p><p>Torna alle 18:<br />" in html
        assert '<a href="https://stato.example.com">https://stato.example.com</a>.</p>' in html
        assert text.startswith("Server fermo domani.\n\nTorna alle 18:")
        # A way out in both parts, and in the header.
        assert extra["unsubscribe_url"] in html and extra["unsubscribe_url"] in text
    finally:
        settings_store.delete_value(db_session, "public_base_url")
        settings_store.delete_value(db_session, "color_theme")
    assert runtime_config.color_theme() == "rame"


@pytest.mark.parametrize("typed, body", [
    ("<b>Ciao</b> & {{ name }}", "<p>&lt;b&gt;Ciao&lt;/b&gt; &amp; {{ name }}</p>"),
    ("a\r\nb\r\n \r\n\r\nc\n", "<p>a<br />b</p><p>c</p>"),
    ("(vedi https://a.it/x)", '<p>(vedi <a href="https://a.it/x">https://a.it/x</a>)</p>'),
    ("https://a.it/?a=1&b=2", '<p><a href="https://a.it/?a=1&amp;b=2">https://a.it/?a=1&amp;b=2</a></p>'),
    ("https://a.it/x_(y)", '<p><a href="https://a.it/x_(y)">https://a.it/x_(y)</a></p>'),
    ('https://a.it/"onclick=x', '<p><a href="https://a.it/">https://a.it/</a>&quot;onclick=x</p>'),
    ("javascript:alert(1)", "<p>javascript:alert(1)</p>"),
])
def test_typed_text_becomes_safe_html(typed, body):
    from app.services.notification_templates import _text_to_html

    assert _text_to_html(typed) == body


# ---- subject and preview ----

def test_subject_reaches_the_email_and_its_preview(client, db_session, people, monkeypatch):
    sent = {}
    monkeypatch.setattr(mail_service, "send_email",
                        lambda to, subject, *a, **k: sent.update({to: subject}) or True)
    page = client.post("/broadcast", data={
        "message": "Ciao", "subject": "  Server\r\nBcc: <x>  fermo ", "state": "expired"}).text
    assert "Server Bcc: &lt;x&gt; fermo" in page and "np-frame--page" in page
    client.post("/broadcast", data={**_hidden(page), "subject": "Server fermo", "step": "send"})
    assert sent == {"carla@ex.com": "Server fermo"}
    db_session.expire_all()
    assert db_session.exec(select(Broadcast)).one().subject == "Server fermo"


def test_empty_subject_follows_the_language(client, db_session, people, monkeypatch):
    sent = {}
    monkeypatch.setattr(mail_service, "send_email",
                        lambda to, subject, *a, **k: sent.update({to: subject}) or True)
    people["carla"].locale = "fr"
    db_session.add(people["carla"])
    db_session.commit()
    page = client.post("/broadcast", data={"message": "Ciao", "subject": "  "}).text
    client.post("/broadcast", data={**_hidden(page), "step": "send"})
    assert sent == {"anna@ex.com": "Comunicazione", "carla@ex.com": "Annonce"}


def test_subject_too_long_and_back_to_editing(client, db_session, people, outbox):
    page = client.post("/broadcast", data={"message": "Ciao", "subject": "x" * 121}).text
    assert "oggetto è troppo lungo" in page and ">Ciao</textarea>" in page
    page = client.post("/broadcast", data={
        "message": "Ciao", "subject": 'Oggi "chiuso"', "step": "edit"}).text
    assert 'name="subject" value="Oggi &#34;chiuso&#34;"' in page


def test_no_email_preview_without_email_recipients(client, db_session, people):
    assert "np-frame" not in client.post("/broadcast", data={
        "message": "x", "state": "none"}).text


def test_subject_is_the_push_title():
    from app.services import push_texts

    ctx = {"message": "Ciao", "subject": "Oggi {chiuso}"}
    assert push_texts.payload("broadcast", "it", ctx)["title"] == "Oggi {chiuso}"
    assert push_texts.payload("broadcast", "it", {**ctx, "subject": None})["title"] == "Comunicazione"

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
                        lambda to, subject, body, **k: out.append(to) or True)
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

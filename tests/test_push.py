"""Push notifications: devices, encryption, sending and what each message says."""
import base64
import json

import http_ece
import httpx
import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from sqlmodel import select

from app.i18n import LOCALES
from app.models import (
    AppUser, AuditLog, NotificationChannel, NotificationLog, Plan, PushDevice, Role,
    Subscription, SubscriptionStatus, local_date, utcnow,
)
from app.services import (
    broadcast as broadcast_svc, job_runs, mail_service, notification_preview, notifications,
    push, push_texts, settings_store,
)
from app.services import users as users_svc

FCM = "https://fcm.googleapis.com/fcm/send/"


def b64(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def unb64(text):
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


class Browser:
    """The receiving side: own key pair, decrypts like a real browser."""
    def __init__(self, name="one"):
        self.endpoint = FCM + name
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.secret = b"0123456789abcdef"

    @property
    def data(self):
        raw = self.key.public_key().public_bytes(
            serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
        return {"endpoint": self.endpoint, "keys": {"p256dh": b64(raw), "auth": b64(self.secret)}}

    def read(self, body):
        return json.loads(http_ece.decrypt(
            body, private_key=self.key, auth_secret=self.secret, version="aes128gcm"))

    def add_to(self, session, user, **kw):
        d = self.data
        return push.register(session, user, endpoint=d["endpoint"], activate=True,
                             label="Test", **d["keys"], **kw)


@pytest.fixture
def service(monkeypatch):
    """Fake push service: records requests, answers with .status (by endpoint)."""
    class Service:
        status, by_endpoint, calls, error = 201, {}, [], None
    svc = Service()
    svc.by_endpoint, svc.calls = {}, []

    def post(url, *, content, headers, timeout, follow_redirects):
        assert follow_redirects is False
        svc.calls.append((url, content, headers))
        if svc.error:
            raise svc.error
        return httpx.Response(svc.by_endpoint.get(url, svc.status))
    monkeypatch.setattr(push.httpx, "post", post)
    return svc


def _mk(session, name="Push User", role=Role.user, **kw):
    u = AppUser(role=role, real_name=name, **kw)
    session.add(u)
    session.commit()
    session.refresh(u)
    return u


def _sub(session, user, days):
    from datetime import timedelta
    plan = session.exec(select(Plan).where(Plan.slug == "bronze")).one()
    sub = Subscription(user_id=user.id, plan_id=plan.id, status=SubscriptionStatus.active,
                       start_at=utcnow(), expiry_at=utcnow() + timedelta(days=days))
    session.add(sub)
    session.commit()
    session.refresh(sub)
    return sub


def _logs(session, channel=NotificationChannel.push):
    return session.exec(select(NotificationLog).where(NotificationLog.channel == channel)).all()


# ---- Protocol ----

def test_message_is_readable_only_by_the_browser_and_signed(db_session, service):
    user, browser = _mk(db_session), Browser()
    browser.add_to(db_session, user)
    assert push.send_to_user(db_session, user.id, {"title": "Città", "body": "è 😀"}) is True
    url, body, headers = service.calls[0]
    assert url == browser.endpoint and b"Citt" not in body
    assert browser.read(body) == {"title": "Città", "body": "è 😀"}
    assert headers["Content-Encoding"] == "aes128gcm" and int(headers["TTL"]) > 0

    token, k = headers["Authorization"].removeprefix("vapid t=").split(", k=")
    assert k == push.public_key(db_session)
    head, claims, sig = token.split(".")
    raw = unb64(sig)
    public = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), unb64(k))
    public.verify(encode_dss_signature(int.from_bytes(raw[:32], "big"),
                                       int.from_bytes(raw[32:], "big")),
                  f"{head}.{claims}".encode(), ec.ECDSA(hashes.SHA256()))
    claims = json.loads(unb64(claims))
    assert claims["aud"] == "https://fcm.googleapis.com"
    assert claims["sub"].startswith("https://")  # Apple refuses anything else


def test_private_key_is_stored_encrypted(db_session):
    from app.models import AppSetting

    push.public_key(db_session)
    private = settings_store.get_value(db_session, "push_vapid_private")
    assert private and private not in db_session.get(AppSetting, "push_vapid_private").value


@pytest.mark.parametrize("url", [
    "http://fcm.googleapis.com/x", "https://192.168.1.1/x", "https://localhost/x",
    "https://fcm.googleapis.com.evil.com/x", "https://evil.com/fcm.googleapis.com",
    "https://fcm.googleapis.com@evil.com/", "https://fcm.googleapis.com:8443/x",
    "https://evilpush.apple.com/x", "https://notify.windows.com.evil.com/", "file:///etc/passwd",
    "https://[::1", "",
])
def test_only_real_push_services_are_contacted(url):
    assert push.service_name(url) is None


def test_known_services():
    for url, name in {
        FCM + "a:b": "Google", "https://web.push.apple.com/Q": "Apple",
        "https://updates.push.services.mozilla.com/wpush/v2/x": "Mozilla",
        "https://wns2-par02p.notify.windows.com/w/?token=x": "Microsoft",
    }.items():
        assert push.service_name(url) == name


@pytest.mark.parametrize("change", [
    {"p256dh": "AAAA"}, {"p256dh": b64(b"\x04" + b"\x01" * 64)}, {"auth": "AAAA"},
    {"p256dh": "é"}, {"auth": "a"},
])
def test_bad_browser_keys_are_refused(client, db_session, login_as, change):
    login_as(client, _mk(db_session).id)
    data = Browser().data
    data["keys"].update(change)
    assert client.post("/push/devices", json={**data, "activate": True}).status_code == 400
    assert db_session.exec(select(PushDevice)).all() == []


# ---- Sending outcomes ----

def test_gone_device_is_paused_and_not_reported_as_failure(db_session, service):
    user = _mk(db_session)
    device = Browser().add_to(db_session, user)
    service.status = 410
    assert push.send_to_user(db_session, user.id, {}) is False
    db_session.refresh(device)
    assert device.gone and push.reachable(db_session) == set()


def test_expired_subscription_is_renewed_in_place(client, db_session, login_as, service):
    user, old, new = _mk(db_session), Browser("old"), Browser("new")
    old.add_to(db_session, user)
    login_as(client, user.id)
    service.status = 404
    assert client.post("/push/test", json={"endpoint": old.endpoint}).json() == {"ok": False}
    # Offering the dead one again must not revive it.
    assert client.post("/push/devices", json=old.data).json() == {"active": False, "expired": True}
    r = client.post("/push/devices", json={**new.data, "replaces": old.endpoint}).json()
    assert r["active"] is True
    db_session.expire_all()
    assert [d.endpoint for d in push.devices(db_session, user.id)] == [new.endpoint]
    assert push.reachable(db_session) == {user.id}


def test_one_working_device_is_enough(db_session, service):
    user = _mk(db_session)
    a, b = Browser("a"), Browser("b")
    a.add_to(db_session, user)
    b.add_to(db_session, user)
    service.by_endpoint = {a.endpoint: 500}
    assert push.send_to_user(db_session, user.id, {}) is True


def test_failure_text_never_has_the_endpoint(db_session, service):
    user, browser = _mk(db_session), Browser("secret-token")
    browser.add_to(db_session, user)
    service.status = 500
    with pytest.raises(push.PushError, match="^Google: HTTP 500$"):
        push.send_to_user(db_session, user.id, {})
    service.error = httpx.ConnectError(f"cannot reach {browser.endpoint}")
    with pytest.raises(push.PushError, match="^Google: ConnectError$"):
        push.send_to_user(db_session, user.id, {})


def test_new_server_key_leaves_old_subscriptions_alone(db_session, service):
    user, browser = _mk(db_session), Browser()
    browser.add_to(db_session, user)
    settings_store.delete_value(db_session, "push_vapid_private")
    assert push.reachable(db_session) == set()
    assert push.send_to_user(db_session, user.id, {}) is False and service.calls == []
    push.public_key(db_session)
    assert push.reachable(db_session) == set()
    # The browser checks in with a subscription made for the new key.
    new = Browser("two")
    d = new.data
    assert push.register(db_session, user, endpoint=new.endpoint, replaces=browser.endpoint,
                         **d["keys"]) is not None
    assert push.reachable(db_session) == {user.id}
    assert len(push.devices(db_session, user.id)) == 1


# ---- Devices ----

def test_turn_on_test_and_turn_off(client, db_session, login_as, service):
    user, browser = _mk(db_session), Browser()
    login_as(client, user.id)
    assert client.get("/push/key").json()["key"] == push.public_key(db_session)
    ua = {"User-Agent": "Mozilla/5.0 (Linux; Android 14) Chrome/140.0 Mobile Safari/537.36"}
    r = client.post("/push/devices", json={**browser.data, "activate": True}, headers=ua).json()
    assert r["active"] is True
    page = client.get("/profile").text
    assert "Chrome · Android" in page and browser.endpoint not in page
    assert client.post("/push/test", json={"endpoint": browser.endpoint}).json() == {"ok": True}
    assert browser.read(service.calls[0][1])["title"]
    client.post("/push/forget", json={"endpoint": browser.endpoint})
    assert push.devices(db_session, user.id) == []
    actions = [a.action for a in db_session.exec(select(AuditLog)).all()]
    assert "push_on" in actions and "push_off" in actions


def test_push_routes_need_a_login(client):
    b = Browser()
    for path, data in (("/push/devices", b.data), ("/push/test", b.data), ("/push/forget", b.data)):
        r = client.post(path, json=data, follow_redirects=False)
        assert r.status_code in (303, 307, 401, 403)


def test_a_removed_device_does_not_come_back_by_itself(client, db_session, login_as):
    user, browser = _mk(db_session), Browser()
    device = browser.add_to(db_session, user)
    login_as(client, user.id)
    client.post(f"/push/devices/{device.id}/remove")
    assert client.post("/push/devices", json=browser.data).json() == {"active": False}
    assert push.devices(db_session, user.id) == []


def test_other_peoples_devices_are_out_of_reach(client, db_session, login_as, service):
    owner, other, browser = _mk(db_session), _mk(db_session, "Other"), Browser()
    device = browser.add_to(db_session, owner)
    login_as(client, other.id)
    client.post(f"/push/devices/{device.id}/remove")
    client.post("/push/forget", json={"endpoint": browser.endpoint})
    assert client.post("/push/test", json={"endpoint": browser.endpoint}).json() == {"ok": False}
    assert client.post("/push/devices", json=browser.data).json() == {"active": False}
    assert len(push.devices(db_session, owner.id)) == 1 and service.calls == []
    # Same browser, and this person pressed the button: it changes hands.
    client.post("/push/devices", json={**browser.data, "activate": True})
    assert push.devices(db_session, owner.id) == []
    assert len(push.devices(db_session, other.id)) == 1


def test_oldest_device_gives_way(db_session):
    user = _mk(db_session)
    for i in range(push.MAX_DEVICES + 1):
        Browser(f"n{i}").add_to(db_session, user)
    left = [d.endpoint for d in push.devices(db_session, user.id)]
    assert len(left) == push.MAX_DEVICES
    assert FCM + "n0" not in left and FCM + f"n{push.MAX_DEVICES}" in left


def test_password_change_pauses_until_the_browser_checks_in(client, db_session, login_as):
    from app.security import hash_password

    user = _mk(db_session, password_hash=hash_password("Old-Passw0rd-123"), username="pushy")
    browser = Browser()
    browser.add_to(db_session, user)
    login_as(client, user.id)
    client.post("/profile/password", data={
        "current_password": "Old-Passw0rd-123", "new_password": "New-Passw0rd-4567",
        "confirm_password": "New-Passw0rd-4567"})
    db_session.expire_all()
    assert push.reachable(db_session) == set()
    assert client.post("/push/devices", json=browser.data).json()["active"] is True
    db_session.expire_all()
    assert push.reachable(db_session) == {user.id}


def test_deleting_the_user_forgets_the_devices(db_session):
    user = _mk(db_session)
    Browser().add_to(db_session, user)
    users_svc.soft_delete(db_session, user)
    assert db_session.exec(select(PushDevice)).all() == []


def test_service_worker_is_at_the_root_and_never_caches_pages(client):
    r = client.get("/sw.js")
    assert r.status_code == 200 and r.headers["cache-control"] == "no-cache"
    assert "javascript" in r.headers["content-type"]
    assert 'addEventListener("fetch"' not in r.text and "caches" not in r.text
    assert client.get("/static/icons/badge-96.png").status_code == 200


# ---- Messages ----

_CTX = {
    "name": "Mario", "user_name": "Mario", "user_id": 7, "plan_name": "Gold",
    "expiry_date": "2027-03-10", "days": 7, "grace_left": 3, "suspended": False,
    "amount_eur": "99.99", "total_eur": "99.99", "note": "SEGRETO", "count": 5,
    "window_days": 7, "left": "99.99 € (3 h)", "time_left": "3 h", "credit": True, "server_name": "Casa", "items": [], "periods": 1, "job": "Backup", "libraries": ["Film 4K"], "message": "Ciao",
}


@pytest.mark.parametrize("locale", LOCALES)
def test_no_amounts_or_notes_on_the_lock_screen(locale):
    types = set(push_texts._TEXTS[locale]) - {"soon", "tomorrow", "today", "overdue", "suspended"}
    assert set(push_texts._TEXTS[locale]) == set(push_texts._TEXTS["en"])
    for type_ in types | {"user_expiry", "user_overdue"}:
        p = push_texts.payload(type_, locale, _CTX)
        assert p["title"] and p["body"] and p["url"].startswith("/")
        for private in ("99.99", "SEGRETO", "{"):
            assert private not in p["title"] + p["body"] + p["url"]


def test_dates_follow_the_language():
    assert "10-03-2027" in push_texts.payload("user_renewal_paid", "it", _CTX)["body"]
    assert "2027-03-10" in push_texts.payload("user_renewal_paid", "en", _CTX)["body"]


@pytest.mark.parametrize("days,suspended,word", [
    (7, False, "tra 7 giorni"), (1, False, "domani"), (0, False, "oggi"), (0, True, "oggi"),
    (-2, False, "è scaduto"), (-2, True, "rinnova"),
])
def test_expiry_wording(days, suspended, word):
    ctx = {**_CTX, "days": days, "suspended": suspended}
    assert word in push_texts.payload("user_expiry", "it", ctx)["body"]


def test_longest_broadcast_fits_a_push(db_session, service):
    user, browser = _mk(db_session), Browser()
    browser.add_to(db_session, user)
    p = push_texts.payload("broadcast", "it", {"message": "👨‍👩‍👧 {x} %s\n" * 400})
    assert push.send_to_user(db_session, user.id, p)
    assert len(service.calls[0][1]) < 4096
    assert browser.read(service.calls[0][1])["body"].endswith("…")


# ---- Hooked into the notifications ----

def test_reminder_goes_out_once_on_push(db_session, service):
    user, browser = _mk(db_session, locale="it"), Browser()
    browser.add_to(db_session, user)
    sub = _sub(db_session, user, 7)
    notifications.notify_expiry(db_session, sub, 7)
    notifications.notify_expiry(db_session, sub, 7)
    assert len(service.calls) == 1
    shown = local_date(sub.expiry_at).strftime("%d-%m-%Y")
    assert shown in browser.read(service.calls[0][1])["body"]
    row, = _logs(db_session)
    preview = notification_preview.build_preview(db_session, row)
    assert preview.available and shown in preview.text


def test_a_push_outage_does_not_stop_the_others(db_session, service, monkeypatch):
    mails = []
    monkeypatch.setattr(mail_service, "send_email", lambda *a, **k: mails.append(a) or True)
    user = _mk(db_session, notify_email="x@example.com")
    Browser().add_to(db_session, user)
    service.status = 503
    sub = _sub(db_session, user, 7)
    assert notifications.notify_expiry_manual(db_session, sub) == 1
    assert len(mails) == 1
    row, = _logs(db_session)
    assert row.status == "failed" and "HTTP 503" in row.error
    # Not counted as delivered: the next scan tries again.
    service.status = 201
    notifications.notify_expiry(db_session, sub, 7)
    assert [r.status for r in _logs(db_session)] == ["failed", "sent"]


def test_nothing_is_logged_for_who_has_no_device(db_session, service):
    notifications.notify_expiry(db_session, _sub(db_session, _mk(db_session), 7), 7)
    assert _logs(db_session) == [] and service.calls == []


def test_broadcast_reaches_push_only_users(client, db_session, login_as, service):
    admin = _mk(db_session, "Boss", Role.admin)
    user, browser = _mk(db_session, "OnlyPush", locale="it"), Browser()
    browser.add_to(db_session, user)
    assert broadcast_svc.channels(user, push.reachable(db_session)) == [NotificationChannel.push]
    login_as(client, admin.id)
    page = client.post("/broadcast", data={"message": "Manutenzione"}).text
    assert "Push" in page
    assert broadcast_svc.broadcast(db_session, "Manutenzione stasera") == 1
    assert browser.read(service.calls[0][1]) == {
        "title": "Comunicazione", "body": "Manutenzione stasera", "url": "/"}
    row, = _logs(db_session)
    assert notification_preview.build_preview(db_session, row).text == "Manutenzione stasera"
    # And a reminder can be sent to them from the users list.
    _sub(db_session, user, 5)
    assert f'data-id="{user.id}" data-remind' in client.get("/users").text


def test_job_problem_tells_superadmins_once_a_day(db_session, service):
    boss = db_session.exec(select(AppUser).where(AppUser.role == Role.superadmin)).one()
    admin = _mk(db_session, "Adm", Role.admin)
    browser = Browser()
    browser.add_to(db_session, boss)
    Browser("adm").add_to(db_session, admin)
    notifications.notify_job_problem("db_backup", job_runs.OK)
    notifications.notify_job_problem("db_backup", job_runs.SKIPPED)
    assert service.calls == []
    notifications.notify_job_problem("db_backup", job_runs.FAILED)
    notifications.notify_job_problem("db_backup", job_runs.FAILED)
    assert [c[0] for c in service.calls] == [browser.endpoint]
    shown = browser.read(service.calls[0][1])
    assert shown["url"] == "/settings?group=jobs" and "{" not in shown["body"]
    row, = _logs(db_session)
    assert notification_preview.build_preview(db_session, row).text == shown["body"]


def test_scheduler_reports_the_failed_job(db_session, monkeypatch):
    from app import scheduler

    seen = []
    monkeypatch.setattr(notifications, "notify_job_problem", lambda *a: seen.append(a))
    monkeypatch.setitem(scheduler.job_by_id("db_backup"), "fn", lambda: job_runs.FAILED)
    assert scheduler.run_job_now("db_backup")
    assert seen == [("db_backup", job_runs.FAILED)]


def test_bulk_reminder_reaches_push_only_users(client, db_session, login_as, service):
    login_as(client, _mk(db_session, "Boss", Role.admin).id)
    user, browser = _mk(db_session, "OnlyPush"), Browser()
    browser.add_to(db_session, user)
    _sub(db_session, user, 5)
    client.post("/users/bulk/remind", data={"ids": [user.id]})
    assert [c[0] for c in service.calls] == [browser.endpoint]

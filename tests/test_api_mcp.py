"""The MCP server: both generations of the protocol, and the API's own rules."""
import json

import pytest
from sqlmodel import func, select

from app.api import mcp
from app.auth import throttle
from app.models import AuditLog, Renewal, local_date, utcnow
from tests.test_api import API, _error, _get, _person, boss  # noqa: F401 - fixtures
from tests.test_api_write import keys, plex, told  # noqa: F401 - fixtures

NEW = "2026-07-28"


def _post(client, key, message, **headers):
    return client.post(f"{API}/mcp", json=message, headers={"Authorization": f"Bearer {key}", **headers})


def _old(client, key, method, params=None, **headers):
    return _post(client, key, {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}, **headers)


def _new(client, key, method, params=None, headers=None, version=NEW):
    params = {**(params or {}), "_meta": {
        "io.modelcontextprotocol/protocolVersion": version, "io.modelcontextprotocol/clientCapabilities": {}}}
    sent = {"MCP-Protocol-Version": version, "Mcp-Method": method}
    if "name" in params:
        sent["Mcp-Name"] = params["name"]
    return _post(client, key, {"jsonrpc": "2.0", "id": "a", "method": method, "params": params},
                 **{**sent, **(headers or {})})


def _tool(client, key, name, /, **arguments):
    """(is it an error, the text or the JSON)"""
    result = _old(client, key, "tools/call", {"name": name, "arguments": arguments}).json()["result"]
    text = result["content"][0]["text"]
    return result["isError"], text if result["isError"] else json.loads(text)


def test_with_the_handshake(client, keys):  # noqa: F811
    hello = _old(client, keys["ro"], "initialize", {
        "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}})
    result = hello.json()["result"]
    assert result["protocolVersion"] == "2025-06-18" and result["serverInfo"]["name"] == "AccessFlow"
    assert "mcp-session-id" not in hello.headers
    done = _post(client, keys["ro"], {"jsonrpc": "2.0", "method": "notifications/initialized"})
    assert done.status_code == 202 and done.content == b""
    assert _old(client, keys["ro"], "ping").json() == {"jsonrpc": "2.0", "id": 1, "result": {}}
    listed = _old(client, keys["ro"], "tools/list", **{"MCP-Protocol-Version": "2025-06-18"}).json()["result"]
    assert set(listed) == {"tools"}
    # A version from the future gets the newest one that has a handshake.
    assert _old(client, keys["ro"], "initialize", {"protocolVersion": "2099-01-01"}) \
        .json()["result"]["protocolVersion"] == "2025-11-25"
    for method in ("GET", "DELETE"):
        resp = client.request(method, f"{API}/mcp", headers={"Authorization": f"Bearer {keys['ro']}"})
        assert _error(resp) == (405, "method_not_allowed")


def test_without_the_handshake(client, db_session, keys):  # noqa: F811
    found = _new(client, keys["ro"], "server/discover").json()["result"]
    assert found["resultType"] == "complete" and found["supportedVersions"][0] == NEW
    assert found["_meta"]["io.modelcontextprotocol/serverInfo"]["name"] == "AccessFlow"
    listed = _new(client, keys["ro"], "tools/list").json()["result"]
    assert listed["cacheScope"] == "private" and listed["ttlMs"] > 0
    called = _new(client, keys["ro"], "tools/call", {"name": "whoami", "arguments": {}}).json()["result"]
    assert called["resultType"] == "complete" and called["isError"] is False

    def code(resp):
        return resp.status_code, resp.json()["error"]["code"]

    assert code(_new(client, keys["ro"], "initialize")) == (404, -32601)
    assert code(_new(client, keys["ro"], "tools/list", headers={"Mcp-Method": "ping"})) == (400, -32020)
    assert code(_new(client, keys["ro"], "tools/list", headers={"MCP-Protocol-Version": "2025-11-25"})) == (400, -32020)
    who = {"name": "whoami", "arguments": {}}
    assert code(_new(client, keys["ro"], "tools/call", who, headers={"Mcp-Name": "jobs"})) == (400, -32020)
    assert _new(client, keys["ro"], "tools/call", who, headers={"Mcp-Name": "=?base64?d2hvYW1p?="}).status_code == 200
    other = _new(client, keys["ro"], "tools/list", version="2099-01-01")
    assert code(other) == (400, -32022) and NEW in other.json()["error"]["data"]["supported"]


def test_each_key_sees_what_it_can_do(client, keys):  # noqa: F811
    names = {a: {t["name"]: t for t in _old(client, k, "tools/list").json()["result"]["tools"]}
             for a, k in keys.items()}
    assert set(names["ro"]) < set(names["rw"]) < set(names["danger"])
    assert all(t["annotations"]["readOnlyHint"] for t in names["ro"].values())
    assert set(names["danger"]) - set(names["rw"]) == {"delete_user", "remove_from_plex", "send_broadcast"}
    assert "record_payment" in names["rw"] and "delete_user" not in names["rw"]
    for tool in names["danger"].values():
        text = json.dumps(tool)
        assert "$ref" not in text and '"null"' not in text and tool["description"]
        schema = tool["inputSchema"]
        assert set(schema["required"]) <= set(schema["properties"]) and schema["additionalProperties"] is False


def test_answers_are_explained(client, keys):  # noqa: F811
    """An assistant took "to remove" for people who still have access."""
    tools = {t["name"]: t["description"] for t in _old(client, keys["ro"], "tools/list").json()["result"]["tools"]}
    assert "to_remove: Subscription over, still members" in tools["overview"]
    assert "access_suspended: true = no library any more" in tools["who_to_remove"]


def test_calls_follow_the_rules_of_the_api(client, db_session, keys, plex, told, boss):  # noqa: F811
    ann = _person(db_session, "Ann & Co", days=3)
    failed, page = _tool(client, keys["ro"], "list_users", q="Ann &", state=["soon", "expired"], limit=5)
    assert not failed and [u["name"] for u in page["items"]] == ["Ann & Co"]
    assert page == _get(client, keys["ro"], "/users", q="Ann &", limit=5).json()

    pay = {"user_id": ann.id, "reference": "PayPal 1", "idempotency_key": "città 1"}
    assert _tool(client, keys["ro"], "record_payment", **pay) == (True, "read_only_key: This key can only read")
    assert _tool(client, keys["rw"], "delete_user", user_id=ann.id)[1].startswith("not_allowed")
    first = _tool(client, keys["rw"], "record_payment", **pay)
    assert first[0] is False and _tool(client, keys["rw"], "record_payment", **pay) == first
    # The second time it's told that nothing was done: it can't see the header.
    def said(**arguments):
        result = _old(client, keys["rw"], "tools/call", {"name": "record_payment", "arguments": arguments})
        return [c["text"] for c in result.json()["result"]["content"][1:]]
    assert said(**pay) == [mcp._REPEATED]
    db_session.expire_all()
    assert db_session.exec(select(func.count(Renewal.id))).one() == 1 and len(told) == 1
    entry = db_session.exec(select(AuditLog).where(AuditLog.action == "pay_renewal")).one()
    assert entry.actor_id == boss.id and json.loads(entry.detail)["api_key"] == "key rw"

    assert said(**{**pay, "idempotency_key": "PayPal 2"}) == []  # another payment
    db_session.expire_all()
    assert db_session.exec(select(func.count(Renewal.id))).one() == 2

    label = _tool(client, keys["rw"], "add_label", user_id=ann.id, label="Città / x")[1]
    assert label["labels"] == ["Città / x"]
    assert _tool(client, keys["rw"], "remove_label", user_id=ann.id, label="Città / x")[1]["labels"] == []

    for arguments, wrong in (({}, "user_id"), ({"user_id": "1/../2"}, "user_id"), ({"user_id": ann.id, "x": 1}, "x"),
                             ({"user_id": ann.id}, "expires_on"),
                             ({"user_id": ann.id, "expires_on": "tomorrow"}, "expires_on")):
        failed, text = _tool(client, keys["rw"], "set_expiry", **arguments)
        assert failed and wrong in text, arguments


def test_the_key_is_always_needed(client, db_session, keys, boss, login_as):  # noqa: F811
    login_as(client, boss.id)
    hello = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
    assert _error(client.post(f"{API}/mcp", json=hello)) == (401, "missing_key")
    assert _error(_post(client, "af_ro_" + "x" * 43, hello)) == (401, "invalid_key")


def test_a_call_counts_once(client, keys, monkeypatch):  # noqa: F811
    monkeypatch.setattr(throttle, "API_MAX_HITS", 3)
    codes = [_old(client, keys["ro"], "tools/call", {"name": "list_plans"}).status_code for _ in range(4)]
    assert codes == [200, 200, 200, 429]


def test_a_failure_inside_is_told_and_logged(client, db_session, keys, monkeypatch, caplog):  # noqa: F811
    monkeypatch.setattr("app.api.read.worklist", None)
    monkeypatch.setattr("app.api.read.reports", None)
    failed, text = _tool(client, keys["ro"], "report_monthly")
    assert failed and text.startswith("internal_error") and "report_monthly failed" in caplog.text


@pytest.mark.parametrize("raw", [
    b"", b"{", b"[]", b"[" * 50_000, b"null", b'"x"', b"\xff\xfe", b"{}",
    b'{"jsonrpc":"2.0","id":1}', b'{"jsonrpc":"1.0","id":1,"method":"ping"}',
    b'{"jsonrpc":"2.0","id":null,"method":"ping"}', b'{"jsonrpc":"2.0","id":true,"method":"ping"}',
    b'{"jsonrpc":"2.0","id":{},"method":"ping"}', b'{"jsonrpc":"2.0","id":1,"method":["ping"]}',
    b'{"jsonrpc":"2.0","id":1,"method":"nope"}', b'{"jsonrpc":"2.0","id":1,"method":"tools/call"}',
    b'{"jsonrpc":"2.0","id":1,"method":"ping","params":[1]}',
    b'{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":["x"]}}',
    b'{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"whoami","arguments":[1]}}',
    b'{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{"_meta":{"io.modelcontextprotocol/protocolVersion":[]}}}',
])
def test_odd_messages(client, keys, raw):  # noqa: F811
    resp = client.post(f"{API}/mcp", content=raw, headers={"Authorization": f"Bearer {keys['ro']}"})
    assert resp.status_code in (200, 400) and resp.json()["error"]["code"] < 0


def test_every_tool_with_odd_arguments(client, db_session, keys, plex, told, monkeypatch):  # noqa: F811
    monkeypatch.setattr(throttle, "API_MAX_HITS", 10**9)
    monkeypatch.setattr("app.services.broadcast.broadcast", lambda *_a, **_k: 1 / 0)  # never sent here
    ann = _person(db_session, "Ann", days=3)
    api = next(r for r in client.app.routes if getattr(r, "name", "") == "api").app
    for name, tool in mcp._tools(api).items():
        for argument, place in tool["where"].items():
            for value in ("", "\x00", "à€😀\n", -1, 10**30, 1.5, True, [], {}, [None], {"a": [1]}, "x" * 3000):
                given = {"user_id": ann.id} if "user_id" in tool["where"] else {}
                failed, text = _tool(client, keys["danger"], name, **{**given, argument: value})
                assert not failed or not text.startswith("internal_error"), (name, argument, value, text)


def test_today_is_the_servers(client, keys):  # noqa: F811
    assert _tool(client, keys["ro"], "whoami")[1]["today"] == local_date(utcnow()).isoformat()

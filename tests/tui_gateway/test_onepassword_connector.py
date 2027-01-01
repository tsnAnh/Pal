"""``connectors.onepassword.*`` and the 1Password rows of the Pal catalog: real gateway handlers, a temp
``HERMES_HOME`` with a named profile, a stand-in ``op`` and made-up tokens."""

from __future__ import annotations

import json
import logging

import pytest

from agent.vault_backends import onepassword_connection
from agent.vault_backends.onepassword import forget_listings
from tests.agent.test_onepassword_connection import BAD_TOKEN, TOKEN, FakeOp
from tui_gateway import server

pytestmark = pytest.mark.platforms("posix")  # the stand-in op is a shebang script; the handlers are host-agnostic


@pytest.fixture
def home(tmp_path, monkeypatch):
    root = tmp_path / "home"
    (root / "profiles" / "work").mkdir(parents=True)
    monkeypatch.setenv("HERMES_HOME", str(root))
    monkeypatch.delenv("OP_SERVICE_ACCOUNT_TOKEN", raising=False)
    return root


@pytest.fixture
def op(home, tmp_path):
    folder = tmp_path / "bin"
    folder.mkdir()
    fake = FakeOp(folder)
    for config in (home / "config.yaml", home / "profiles" / "work" / "config.yaml"):
        config.write_text(json.dumps({"vault": {"onepassword": {"binary_path": str(fake.exe)}}}), encoding="utf-8")
    forget_listings()
    yield fake
    forget_listings()


def _call(method, **params):
    return server._methods[method](1, {"profile": "work", **params})


def _ok(method, **params):
    response = _call(method, **params)
    assert "error" not in response, response
    return response["result"]


def _reason(response):
    return response["error"]["data"]["reason"]


def _row():
    return {r["slug"]: r for r in _ok("connectors.catalog")["connectors"]}["onepassword"]


def test_setup_has_two_steps_and_the_token_goes_in_a_masked_field(op):
    row = _row()
    assert (row["name"], row["method"], row["status"], row["mcp_url"]) == ("1Password", "service_account", "not_connected", None)
    make, paste = row["setup_guide"]["steps"]
    assert (make["kind"], paste["kind"]) == ("open_page", "paste")
    for vault in ("Personal", "Private", "Employee", "Shared"):
        assert vault in make["body"]
    assert [(f["id"], f["secret"], f["prefixes"]) for f in paste["fields"]] == [("token", True, ["ops_"])]


def test_connect_status_and_disconnect_never_echo_the_token(op, home, caplog):
    caplog.set_level(logging.DEBUG)
    connected = _ok("connectors.onepassword.connect", token=TOKEN)
    assert connected == {"connected": True, "cli_installed": True, "needs_reconnect": False,
                         "vaults": [{"name": "Family", "items": 3}, {"name": "Pal", "items": 0}], "items": 3,
                         "saves_to": "Pal", "read_only": False, "message": None}
    assert _ok("connectors.onepassword.status") == connected and _row()["status"] == "connected"
    refused = _call("connectors.onepassword.connect", token=BAD_TOKEN)
    assert _reason(refused) == "INVALID_TOKEN" and _ok("connectors.onepassword.status") == connected
    malformed = _call("connectors.onepassword.connect", token=[BAD_TOKEN])
    assert _reason(malformed) == "INVALID_PARAMS"
    gone = _ok("connectors.onepassword.disconnect")
    assert gone["removed"] and "Delete the service account in 1Password" in gone["message"]
    assert _ok("connectors.onepassword.status")["connected"] is False and _row()["status"] == "not_connected"
    seen = json.dumps([connected, refused, malformed, gone]) + caplog.text
    assert TOKEN not in seen and BAD_TOKEN not in seen
    for file in home.rglob("*"):
        assert not file.is_file() or TOKEN.encode() not in file.read_bytes(), file


@pytest.mark.parametrize("change, reason", [
    ({"vaults": {}}, "NO_VAULT"), ({"fail": "[ERROR] (429) Too Many Requests"}, "RATE_LIMITED"),
    ({"fail": "[ERROR] dial tcp: no such host"}, "CHECK_UNAVAILABLE")])
def test_the_check_names_what_is_wrong(op, change, reason):
    op.set(**change)
    assert _reason(_call("connectors.onepassword.connect", token=TOKEN)) == reason
    assert _ok("connectors.onepassword.status")["connected"] is False


def test_a_token_that_can_only_read_connects_and_says_so(op):
    op.set(read_only=["family", "pal"])
    connected = _ok("connectors.onepassword.connect", token=TOKEN)
    assert connected["read_only"] and connected["saves_to"] is None and "can only read" in connected["message"]


def test_a_server_without_op_says_so_before_and_at_the_check(home, monkeypatch):
    monkeypatch.setattr("tui_gateway.onepassword_connector.is_installed", lambda _name: False)
    monkeypatch.setattr("agent.vault_backends.base.is_installed", lambda _name: False)
    assert "(op)" in _row()["notes"] and "(op)" in _ok("connectors.onepassword.status")["message"]
    refused = _call("connectors.onepassword.connect", token=TOKEN)
    assert _reason(refused) == "NEEDS_SETUP" and "Install it on the server" in refused["error"]["message"]


def test_a_rejected_token_shows_reconnect(op):
    _ok("connectors.onepassword.connect", token=TOKEN)
    onepassword_connection.ConnectionSignIn(onepassword_connection.load()).refused(rejected=True)
    assert _row()["status"] == "needs_reconnect" and _ok("connectors.onepassword.status")["needs_reconnect"]


def test_the_two_action_rows_take_auto_ask_and_off(op):
    assert _reason(_call("connectors.details.policy.set", slug="onepassword", group="write", mode="ask")) == "CONNECTION_NOT_FOUND"
    _ok("connectors.onepassword.connect", token=TOKEN)
    shown = _ok("connectors.details", slug="onepassword")
    assert [(t["title"], t["group"]) for t in shown["tools"]] == [("Web sign-in and codes", "read"), ("Saving accounts", "write")]
    assert shown["policy"] == {"read": "auto", "write": "auto"}
    for group in ("read", "write"):
        for mode in ("ask", "off", "auto"):
            assert _ok("connectors.details.policy.set", slug="onepassword", group=group, mode=mode)["policy"][group] == mode
    assert _reason(_call("connectors.details.policy.set", slug="onepassword", group="tool", mode="on")) == "INVALID_POLICY"
    assert _reason(_call("connectors.details.policy.set", slug="linear", group="write", mode="auto")) == "INVALID_POLICY"


def test_only_the_owner_can_read_or_change_the_connection(op, home, monkeypatch):
    _ok("connectors.onepassword.connect", token=TOKEN)
    monkeypatch.setattr("tui_gateway.ws_legacy_fallback.connection_profile_home", lambda: home / "profiles" / "work")
    calls = [("connectors.onepassword.status", {}), ("connectors.onepassword.connect", {"token": TOKEN}),
             ("connectors.onepassword.disconnect", {}),
             ("connectors.details.policy.set", {"slug": "onepassword", "group": "write", "mode": "off"})]
    assert {_reason(_call(method, **params)) for method, params in calls} == {"NOT_OWNER"}


def test_connecting_1password_from_a_bots_page_allows_it_for_that_bot_only(op, home, monkeypatch):
    from tools.connector_access import State, listing

    def state():
        return {app.slug: found for app, found in listing()}["onepassword"]

    assert state() is State.NOT_CONNECTED
    _ok("connectors.onepassword.connect", token=TOKEN)
    assert _row()["allowed"] is True
    assert state() is State.NEEDS_PERMISSION and not onepassword_connection.bot_may_use_connection()
    monkeypatch.setenv("HERMES_HOME", str(home / "profiles" / "work"))
    assert state() is State.ALLOWED and onepassword_connection.bot_may_use_connection()


def test_api_keys_in_commands_is_its_own_action_off_until_chosen(op):
    command = "onepassword_commands"
    before = _call("connectors.details.policy.set", slug=command, group="read", mode="auto")
    assert _reason(before) == "CONNECTION_NOT_FOUND"
    _ok("connectors.onepassword.connect", token=TOKEN)
    shown = _ok("connectors.details", slug=command)
    assert shown["policy"] == {"read": "off"} and shown["slug"] == command
    [tool] = shown["tools"]
    assert (tool["title"], tool["group"]) == ("API keys in commands", "read")
    assert "could send it" in tool["description"]
    for group in ("read", "write"):
        _ok("connectors.details.policy.set", slug="onepassword", group=group, mode="auto")
    assert _ok("connectors.details", slug=command)["policy"] == {"read": "off"}
    for mode in ("ask", "auto"):
        assert _ok("connectors.details.policy.set", slug=command, group="read", mode=mode)["policy"] == {"read": mode}
    for group in ("read", "write"):
        _ok("connectors.details.policy.set", slug="onepassword", group=group, mode="off")
    _ok("connectors.onepassword.connect", token=TOKEN)
    assert _ok("connectors.details", slug=command)["policy"] == {"read": "auto"}
    assert _ok("connectors.details", slug="onepassword")["policy"] == {"read": "off", "write": "off"}
    for group, mode in (("write", "auto"), ("read", "on"), ("tool", "off")):
        refused = _call("connectors.details.policy.set", slug=command, group=group, mode=mode)
        assert _reason(refused) == "INVALID_POLICY"
    assert command not in [r["slug"] for r in _ok("connectors.catalog")["connectors"]]


def test_only_the_owner_turns_on_api_keys_in_commands(op, home, monkeypatch):
    _ok("connectors.onepassword.connect", token=TOKEN)
    monkeypatch.setattr("tui_gateway.ws_legacy_fallback.connection_profile_home", lambda: home / "profiles" / "work")
    refused = _call("connectors.details.policy.set", slug="onepassword_commands", group="read", mode="auto")
    assert _reason(refused) == "NOT_OWNER"

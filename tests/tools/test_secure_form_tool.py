"""The ``secure_form`` tool: what it refuses before opening a form, what the model gets back, and where it exists."""
import json

import pytest

from tools.secure_form_spec import FormArgError, parse_spec
from tools.secure_form_tool import UNAVAILABLE, secure_form_tool

SECRET = {"kind": "secret", "title": "Weather key", "fields": [{"id": "key", "label": "Weather API key"}]}
CREDENTIAL = {"kind": "credential", "title": "Sign in", "site": "https://example.com/login", "fields": [
    {"id": "user", "label": "Email", "secret": False, "role": "email"},
    {"id": "pass", "label": "Password", "role": "password"}]}


def _with(base, **changes):
    return {**base, **changes}


@pytest.mark.parametrize("args", [
    _with(SECRET, kind="vault"),
    _with(SECRET, fields=[]),
    _with(SECRET, fields=[{"id": "k", "label": "K"}] * 2),
    _with(SECRET, fields=[{"id": "bad id", "label": "K"}]),
    _with(SECRET, fields=[{"id": "k", "label": "K", "role": "password"}]),
    _with(SECRET, fields=[{"id": "k", "label": "K", "value": "typed-by-the-model"}]),
    _with(SECRET, fields=[{"id": f"k{n}", "label": "K"} for n in range(9)]),
    _with(SECRET, steps=["x"]),
    _with(CREDENTIAL, site="not a url"),
    {key: value for key, value in CREDENTIAL.items() if key != "site"},
    _with(CREDENTIAL, fields=CREDENTIAL["fields"][:1]),
    _with(CREDENTIAL, fields=[*CREDENTIAL["fields"], {"id": "u2", "label": "User", "role": "username"}]),
    _with(CREDENTIAL, fields=[*CREDENTIAL["fields"], {"id": "p2", "label": "Again", "role": "password"}]),
    _with(CREDENTIAL, fields=[CREDENTIAL["fields"][0], {**CREDENTIAL["fields"][1], "optional": True}]),
    {"kind": "takeover", "title": "Solve the captcha"},
    {"kind": "takeover", "title": "Solve it", "steps": ["a"] * 6},
    {"kind": "takeover", "title": "Solve it", "steps": ["a"], "fields": [{"id": "k", "label": "K"}]},
    {"kind": "connector", "title": "Connect", "service": "github", "fields": [{"id": "k", "label": "K"}]},
    {"kind": "connector", "title": "Connect"},
    {"kind": "secret", "title": "x" * 500, "fields": SECRET["fields"]},
])
def test_a_form_the_model_got_wrong_never_opens(args):
    asked = []
    result = json.loads(secure_form_tool(args, callback=lambda spec: asked.append(spec)))
    assert "error" in result and not asked


def test_the_connector_form_asks_for_what_the_catalog_says_never_for_what_the_model_names():
    spec = parse_spec({"kind": "connector", "title": "Connect GitHub", "service": "github"})
    assert [(f.id, f.secret, f.optional) for f in spec.fields] == [("MCP_GITHUB_API_KEY", True, False)]
    assert spec.service_name == "Github"
    for service in ("linear", "no-such-service"):
        assert parse_spec({"kind": "connector", "title": "Connect", "service": service}).fields == ()


def test_the_wire_card_names_labels_only():
    card = parse_spec(CREDENTIAL).card()
    assert card["form_kind"] == "credential" and card["site"] == "https://example.com/login"
    assert card["fields"] == [{"id": "user", "label": "Email", "secret": False, "optional": False},
                              {"id": "pass", "label": "Password", "secret": True, "optional": False}]


def test_the_model_gets_a_status_and_handles_and_nothing_else():
    reply = {"status": "submitted", "form_id": "f1", "handles": {"key": "vault_abc"}, "value": "leak", "secret": "leak"}
    result = json.loads(secure_form_tool(SECRET, callback=lambda spec: reply))
    assert result == {"status": "submitted", "form_id": "f1", "handles": {"key": "vault_abc"}}


@pytest.mark.parametrize("status,mentions", [("expired", "30 minutes"), ("cancelled", "nothing was stored")])
def test_a_form_that_did_not_complete_tells_the_bot_what_to_do(status, mentions):
    result = json.loads(secure_form_tool(SECRET, callback=lambda spec: {
        "status": status, "form_id": "f1", "handles": {"key": "vault_should_not_show"}}))
    assert result["status"] == status and result["handles"] == {} and mentions in result["message"]


def test_no_callback_or_a_failing_one_cancels_with_a_plain_message():
    def boom(spec):
        raise RuntimeError("zz-callback-detail")
    for callback in (None, boom, lambda spec: "nonsense"):
        result = json.loads(secure_form_tool(SECRET, callback=callback))
        assert result == {"status": "cancelled", "form_id": "", "handles": {}, "message": UNAVAILABLE}


def test_only_ios_sessions_carry_the_tool_and_no_bundle_or_safe_list_names_it(monkeypatch):
    monkeypatch.delenv("HERMES_DESKTOP", raising=False)
    import tools.secure_form_tool
    from gateway.session_policy import _resolve_toolsets
    from model_tools import get_tool_definitions
    from tools.toolsets import (
        TOOLSETS, UNTRUSTED_SENDER_SAFE_TOOLS, resolve_toolset, session_disabled_toolsets, session_platform_tool_drops,
    )

    def schema_names(platform):
        disabled = session_disabled_toolsets(None, platform)
        return {tool["function"]["name"] for tool in get_tool_definitions(["secure_form"], disabled, quiet_mode=True, skip_tool_search_assembly=True)}

    assert schema_names("ios") == {"secure_form"}
    for platform in ("telegram", "desktop", "cli", "api_server", None):
        assert schema_names(platform) == set()
        assert "secure_form" in session_platform_tool_drops(platform)
    assert "secure_form" not in session_platform_tool_drops("ios")
    assert "secure_form" in _resolve_toolsets({}, {}, "ios", False)
    assert "secure_form" not in _resolve_toolsets({}, {"agent": {"disabled_toolsets": ["secure_form"]}}, "ios", False)
    assert "secure_form" not in _resolve_toolsets({}, {}, "gui", False)
    assert "secure_form" not in UNTRUSTED_SENDER_SAFE_TOOLS
    assert all("secure_form" not in resolve_toolset(name) for name in TOOLSETS if name != "secure_form")


def test_a_one_shot_session_and_a_delegated_child_never_get_the_tool():
    from tools.delegate_tool_toolsets import DELEGATE_BLOCKED_TOOLS
    from tools.toolsets import session_disabled_toolsets
    assert "secure_form" in session_disabled_toolsets(None, "ios", oneshot=True)
    assert "secure_form" in DELEGATE_BLOCKED_TOOLS


def test_form_args_error_is_a_value_error_with_no_value_in_it():
    with pytest.raises(FormArgError) as raised:
        parse_spec(_with(SECRET, fields=[{"id": "k", "label": "K", "value": "zz-typed-value"}]))
    assert "zz-typed-value" not in str(raised.value) + repr(raised.value)

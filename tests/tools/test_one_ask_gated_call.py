"""One ask per gated call: the owner's pick of the send option on a clarify form that showed the exact call
approves exactly that call once, whatever gate would have asked (an MCP action card, the tainted-turn owner card).

Failure cases first: a changed tool or argument, another pick, a decline, free text, a timeout, a spent or expired
grant, another session or bot, a tool that never asks, and a secret in the arguments must all still reach the
owner's card or be refused, and nothing but a hash of the call is kept."""

import json
import logging

import pytest

from tests.tools import test_mcp_action_gate as mcp
from tests.tools.test_one_ask_outbound_send import OPTIONS, SEND_OPTION, _ask
from tests.tools.test_tainted_turn_gate import COMMAND
from tests.tools.test_tainted_turn_gate import cards as _cards  # noqa: F401 (fixture)
from tests.tools.test_tainted_turn_gate import turn as _turn  # noqa: F401 (fixture)
from tools import outbound_send_grant
from tools.clarify_split import split_clarify_arguments
from tools.clarify_tool import clarify_tool
from tools.tainted_turn_gate import admit_tainted_call

Owner, _call, _register, server = mcp.Owner, mcp._call, mcp._register, mcp.server

TOOL = "mcp__upwork__foo_create_thing"
ARGS = {"job_id": "~0123", "bid": {"amount": 40, "currency": "USD"}, "note": "Hello Ana"}
CANARY = mcp.CANARY


@pytest.fixture(autouse=True)
def _no_grants_between_tests():
    yield
    for scope in list(outbound_send_grant._entries):
        outbound_send_grant.clear_session(scope[0])


@pytest.fixture
def owner_cards(request):
    return request.getfixturevalue("_cards")


@pytest.fixture
def owner_turn(request, owner_cards):
    return request.getfixturevalue("_turn")


def _send(args=None, tool=TOOL, choice=SEND_OPTION):
    return {"tool": tool, "arguments": dict(ARGS if args is None else args), "choice": choice}


def _pick(pick=SEND_OPTION, **kwargs):
    return _ask(pick, send=_send(), **kwargs)[0]


class TestAnMcpActionCard:
    def test_the_pick_runs_the_call_once_with_no_card_and_a_second_identical_call_asks(self, server):
        _register()
        with Owner(choice="deny") as chat:
            assert _pick()["responses"][0]["send_approved"] is True
            assert _call("foo_create_thing", ARGS) == {"result": "ok"}
            assert chat.cards == [] and server.call_tool.await_count == 1
            assert _call("foo_create_thing", ARGS)["code"] == "action_denied"
            assert len(chat.cards) == 1 and server.call_tool.await_count == 1

    def test_key_order_is_ignored(self, server):
        _register()
        reordered = {"note": "Hello Ana", "bid": {"currency": "USD", "amount": 40}, "job_id": "~0123"}
        with Owner(choice="deny") as chat:
            _pick()
            assert _call("foo_create_thing", reordered) == {"result": "ok"} and chat.cards == []

    @pytest.mark.parametrize("changed", [
        {**ARGS, "job_id": "~0124"},
        {**ARGS, "bid": {"amount": "40", "currency": "USD"}},
        {**ARGS, "note": "Hello Ana "},
        {**ARGS, "extra": ""},
        {key: value for key, value in ARGS.items() if key != "note"},
    ], ids=["value", "type", "whitespace", "added-empty-field", "removed-field"])
    def test_any_change_to_the_arguments_still_asks(self, server, changed):
        _register()
        with Owner(choice="deny") as chat:
            _pick()
            assert _call("foo_create_thing", changed)["code"] == "action_denied"
            assert len(chat.cards) == 1 and server.call_tool.await_count == 0

    def test_another_tool_with_the_same_arguments_still_asks(self, server):
        _register()
        with Owner(choice="deny") as chat:
            _pick()
            assert _call("submit_proposal", ARGS)["code"] == "action_denied"
            assert len(chat.cards) == 1 and server.call_tool.await_count == 0

    @pytest.mark.parametrize("pick,outcome", [
        ("Edit first", "submitted"), ("Cancel", "submitted"), ("Something else entirely", "submitted"),
        (SEND_OPTION, "timed_out"), (SEND_OPTION, "cancelled"), (SEND_OPTION, "undelivered"),
    ])
    def test_any_other_answer_approves_nothing(self, server, pick, outcome):
        _register()
        with Owner(choice="deny") as chat:
            assert _pick(pick, outcome=outcome)["responses"][0]["send_approved"] is False
            assert _call("foo_create_thing", ARGS)["code"] == "action_denied" and len(chat.cards) == 1
            assert server.call_tool.await_count == 0

    def test_the_grant_stays_with_the_session_that_asked(self, server):
        _register()
        with Owner(key="chat-a", choice="deny"):
            _pick()
        with Owner(key="some-other-chat", choice="deny") as other:
            assert _call("foo_create_thing", ARGS)["code"] == "action_denied" and len(other.cards) == 1
        with Owner(key="chat-a", choice="deny") as chat:
            assert _call("foo_create_thing", ARGS) == {"result": "ok"} and chat.cards == []

    def test_the_grant_stays_with_the_bot_that_asked(self, server, monkeypatch, tmp_path):
        import hermes_constants
        _register()
        with Owner(choice="deny") as chat:
            _pick()
            with monkeypatch.context() as elsewhere:
                elsewhere.setattr(hermes_constants, "get_hermes_home", lambda: tmp_path / "another-bot")
                assert _call("foo_create_thing", ARGS)["code"] == "action_denied" and len(chat.cards) == 1
            assert _call("foo_create_thing", ARGS) == {"result": "ok"}

    def test_an_expired_grant_asks(self, server, monkeypatch):
        _register()
        monkeypatch.setattr(outbound_send_grant, "GRANT_TTL_SECONDS", -1)
        with Owner(choice="deny") as chat:
            _pick()
            assert _call("foo_create_thing", ARGS)["code"] == "action_denied" and len(chat.cards) == 1

    def test_a_chat_without_the_app_stays_refused_and_a_money_step_stays_refused(self, server):
        _register()
        with Owner(viewer=False, choice="once") as chat:
            _pick()
            assert _call("foo_create_thing", ARGS)["code"] == "approval_unavailable" and chat.cards == []
        with Owner(choice="once") as chat:
            result = _ask(SEND_OPTION, send=_send({"contract_id": "9"}, tool="mcp__upwork__fund_escrow"))[0]
            assert "nothing to approve" in result["error"] and chat.cards == []
            assert _call("fund_escrow", {"contract_id": "9"})["code"] == "action_refused"

    def test_only_a_hash_of_the_call_is_kept_and_no_secret_reaches_a_log(self, server, caplog):
        _register()
        args = {**ARGS, "api_key": CANARY, "memo": f"token {CANARY}"}
        caplog.set_level(logging.DEBUG)
        with Owner(choice="deny"):
            _ask(SEND_OPTION, send=_send(args))
            assert _call("foo_create_thing", args) == {"result": "ok"}
        assert CANARY not in caplog.text
        _ask(SEND_OPTION, send=_send(args))
        assert CANARY not in repr(outbound_send_grant._entries)


class TestWhatClarifyAccepts:
    @pytest.mark.parametrize("tool,args", [
        ("mcp__upwork__upwork__find_jobs", {"q": "python"}),
        ("mcp__upwork__fund_escrow", {"contract_id": "9"}),
        ("mcp__upwork__not_registered", ARGS),
        ("web_search", {"query": "weather"}),
        ("terminal", COMMAND),
    ])
    def test_a_call_that_raises_no_prompt_is_rejected_with_a_clear_error(self, server, tool, args):
        _register()
        result = _ask(SEND_OPTION, send=_send(args, tool=tool))[0]
        assert "raises no approval prompt" in result["error"] and "nothing to approve" in result["error"]

    def test_arguments_that_are_not_plain_json_are_rejected(self, server):
        _register()
        result = _ask(SEND_OPTION, send=_send({"bid": float("nan")}))[0]
        assert "plain JSON" in result["error"]

    def test_the_owner_reads_the_exact_call_with_its_secrets_masked(self, server):
        _register()
        question = {"question": "Run it?", "choices": OPTIONS, "send": _send({**ARGS, "api_key": CANARY})}
        arguments, details = split_clarify_arguments({"questions": [question]})
        assert "foo_create_thing" in details and "~0123" in details and "Hello Ana" in details
        assert CANARY not in details and arguments["questions"][0]["question"] == "Run it?"

    def test_a_call_that_asks_nothing_renders_no_preview(self, server):
        _register()
        question = {"question": "Run it?", "choices": OPTIONS, "send": _send(tool="mcp__upwork__upwork__find_jobs")}
        assert split_clarify_arguments({"questions": [question]}) == ({"questions": [question]}, "")


class TestTheTaintedTurnOwnerCard:
    def test_the_pick_admits_that_call_once_with_no_card(self, owner_cards, owner_turn):
        owner_turn()
        result = _ask(SEND_OPTION, send=_send(COMMAND, tool="terminal"))[0]
        assert result["responses"][0]["send_approved"] is True
        refusal, grant = admit_tainted_call("terminal", COMMAND)
        assert refusal is None and grant is not None and owner_cards == []
        refusal, grant = admit_tainted_call("terminal", COMMAND)
        assert refusal is None and grant is not None and len(owner_cards) == 1

    @pytest.mark.parametrize("tool,args", [("terminal", {"command": "rm -rf /"}), ("write_file", COMMAND)])
    def test_a_changed_call_asks(self, owner_cards, owner_turn, tool, args):
        owner_turn()
        _ask(SEND_OPTION, send=_send(COMMAND, tool="terminal"))
        admit_tainted_call(tool, args)
        assert len(owner_cards) == 1

    def test_another_pick_asks(self, owner_cards, owner_turn):
        owner_turn()
        _ask("Cancel", send=_send(COMMAND, tool="terminal"))
        admit_tainted_call("terminal", COMMAND)
        assert len(owner_cards) == 1

    def test_an_untainted_turn_asks_for_nothing_so_there_is_nothing_to_approve(self, owner_cards, owner_turn):
        owner_turn(tainted=False)
        result = _ask(SEND_OPTION, send=_send(COMMAND, tool="terminal"))[0]
        assert "nothing to approve" in result["error"]


class TestTheOutboundPathIsUnchanged:
    def test_an_outbound_tool_still_needs_a_message_the_owner_can_read_whole(self, server):
        _register()
        result = _ask(SEND_OPTION, send=_send({"action": "send", "params": {"message": f"key {CANARY}", "room_id": "r1"}},
                                              tool="mcp__upwork__send_message"))[0]
        assert "outbound message tool" in result["error"]

    def test_an_outbound_send_still_matches_on_its_message_and_recipient(self, server):
        _register()
        args = {"action": "send", "org_uid": "1", "params": {"message": "Hi Edmund", "room_id": "r1"}}
        with Owner(choice="deny") as chat:
            _ask(SEND_OPTION, send=_send(args, tool="mcp__upwork__send_message"))
            assert _call("send_message", {**args, "org_uid": "2"}) == {"result": "ok"} and chat.cards == []

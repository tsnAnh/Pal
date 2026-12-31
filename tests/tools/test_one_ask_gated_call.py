"""One ask per gated call: the owner's pick of the send option on a clarify form that showed the exact call
approves exactly that call once, whatever gate would have asked (an MCP action card, the tainted-turn owner card).

Failure cases first: a changed tool or argument, another pick, a decline, free text, a timeout, a spent or expired
grant, another session or bot, a tool that never asks, and a secret in the arguments must all still reach the
owner's card or be refused, and nothing but a hash of the call is kept."""

import contextvars
from concurrent.futures import ThreadPoolExecutor
import json
import logging
import threading

import pytest

from agent.delegation_context import delegated_child_context
from agent.reply_delivery import reply_admission
from gateway.session_ingress import admission_author
from tests.tools import test_mcp_action_gate as mcp
from tests.tools.test_one_ask_outbound_send import OPTIONS, SEND_OPTION, _ask
from tests.tools.test_tainted_turn_gate import COMMAND
from tests.tools.test_tainted_turn_gate import cards as _cards
from tests.tools.test_tainted_turn_gate import turn as _turn
from tools import mcp_action_gate, outbound_send_grant
from tools.clarify_split import split_clarify_arguments
from tools.clarify_tool import clarify_tool
from tools.owner_decisions import LIVE_APPROVER, LOCAL_VIEWER
from tools.tainted_turn_gate import admit_tainted_call

Owner, _call, _register, server = mcp.Owner, mcp._call, mcp._register, mcp.server

TOOL = "mcp__upwork__foo_create_thing"
ARGS = {"job_id": "~0123", "bid": {"amount": 40, "currency": "USD"}, "note": "Hello Ana"}
MESSAGE_ARGS = {"action": "send", "params": {"message": "Hi Edmund", "room_id": "r1"}}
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


@pytest.fixture
def completion():
    token = reply_admission.set("admission-1")
    yield
    reply_admission.reset(token)


def _live_pick(pick=SEND_OPTION, *, outcome="submitted", by=LIVE_APPROVER, args=None, tool=TOOL, meanwhile=None):
    def callback(_questions):
        if meanwhile is not None:
            meanwhile()
        return {"answers": {"q0": pick}, "outcome": outcome, "answered_by": {"q0": {by}}}
    question = {"question": "Run it?", "choices": OPTIONS, "send": _send(args, tool=tool)}
    return json.loads(clarify_tool([question], callback=callback))


class TestALivePickOnACompletionTurn:
    """Nobody submitted the turn, so ``Owner(viewer=False)``: a refusal is ``approval_unavailable`` and never a card."""

    def _refused(self, chat, server, args=ARGS, tool="foo_create_thing"):
        assert _call(tool, args)["code"] == "approval_unavailable"
        assert chat.cards == [] and server.call_tool.await_count == 0

    def test_the_exact_call_runs_once_with_no_card(self, server, completion):
        _register()
        with Owner(viewer=False, choice="once") as chat:
            assert _live_pick()["responses"][0]["send_approved"] is True
            assert _call("foo_create_thing", ARGS) == {"result": "ok"}
            assert _call("foo_create_thing", ARGS)["code"] == "approval_unavailable"
            assert chat.cards == [] and server.call_tool.await_count == 1

    def test_simultaneous_calls_run_once(self, server, completion):
        _register()
        with Owner(viewer=False), ThreadPoolExecutor(8) as pool:
            _live_pick()
            barrier = threading.Barrier(8)

            def attempt():
                barrier.wait()
                return mcp_action_gate.gate(mcp.get_runtime_store().action_policies["upwork"], "upwork",
                                            "foo_create_thing", ARGS)[0]
            contexts = [contextvars.copy_context() for _ in range(8)]
            refusals = [f.result() for f in [pool.submit(context.run, attempt) for context in contexts]]
        assert refusals.count(None) == 1

    def test_a_call_that_failed_after_dispatch_is_not_run_again(self, server, completion):
        _register()
        server.call_tool.side_effect = TimeoutError()
        with Owner(viewer=False):
            _live_pick()
            assert "error" in _call("foo_create_thing", ARGS)
            assert _call("foo_create_thing", ARGS)["code"] == "approval_unavailable"
        assert server.call_tool.await_count == 1

    @pytest.mark.parametrize("pick,outcome,by", [
        ("Cancel", "submitted", LIVE_APPROVER), ("yes, go ahead", "submitted", LIVE_APPROVER),
        (SEND_OPTION, "cancelled", LIVE_APPROVER), (SEND_OPTION, "timed_out", LIVE_APPROVER),
        (SEND_OPTION, "queued", LIVE_APPROVER), (SEND_OPTION, "submitted", LOCAL_VIEWER),
        (SEND_OPTION, "submitted", "U0STRANGER"),
    ], ids=["denied", "ordinary-answer", "cancelled", "expired-form", "queued", "no-approve-right", "stranger"])
    def test_an_answer_that_is_not_the_live_pick(self, server, completion, pick, outcome, by):
        _register()
        with Owner(viewer=False) as chat:
            _live_pick(pick, outcome=outcome, by=by)
            self._refused(chat, server)

    @pytest.mark.parametrize("changed", [
        {**ARGS, "bid": {"amount": 45, "currency": "USD"}}, {**ARGS, "connects": 12}, {**ARGS, "boost": 5},
        {**ARGS, "note": "Hello Bea"},
    ], ids=["rate", "connects", "boost", "content"])
    def test_changed_arguments(self, server, completion, changed):
        _register()
        with Owner(viewer=False) as chat:
            _live_pick()
            self._refused(chat, server, changed)

    def test_another_tool(self, server, completion):
        _register()
        with Owner(viewer=False) as chat:
            _live_pick()
            self._refused(chat, server, tool="submit_proposal")

    def test_another_account(self, server, completion):
        _register()
        _register("other")
        with Owner(viewer=False) as chat:
            _live_pick()
            assert _call("foo_create_thing", ARGS, server_name="other")["code"] == "approval_unavailable"
            assert chat.cards == [] and server.call_tool.await_count == 0

    def test_another_session(self, server, completion):
        _register()
        with Owner(key="chat-a", viewer=False):
            _live_pick()
        with Owner(key="some-other-chat", viewer=False) as other:
            self._refused(other, server)

    def test_another_bot(self, server, completion, monkeypatch, tmp_path):
        import hermes_constants
        _register()
        with Owner(viewer=False) as chat:
            _live_pick()
            monkeypatch.setattr(hermes_constants, "get_hermes_home", lambda: tmp_path / "another-bot")
            self._refused(chat, server)

    @pytest.mark.parametrize("later", ["admission-2", None])
    def test_another_turn(self, server, completion, later):
        _register()
        with Owner(viewer=False) as chat:
            _live_pick()
            token = reply_admission.set(later)
            try:
                self._refused(chat, server)
            finally:
                reply_admission.reset(token)

    @pytest.mark.parametrize("by", [LIVE_APPROVER, LOCAL_VIEWER], ids=["live-pick", "respond-only-viewer"])
    @pytest.mark.parametrize("tool,args", [("foo_create_thing", ARGS), ("send_message", MESSAGE_ARGS)],
                             ids=["prepared-call", "plain-message"])
    def test_an_unspent_pick_asks_again_on_the_turn_the_owner_types_next(self, server, completion, tool, args, by):
        _register()
        with Owner(viewer=False):
            assert _live_pick(by=by, args=args, tool=f"mcp__upwork__{tool}")["responses"][0]["send_approved"] is True
        token = reply_admission.set("admission-2")
        try:
            with Owner(viewer=True, choice="deny") as chat:
                assert _call(tool, args)["code"] == "action_denied"
        finally:
            reply_admission.reset(token)
        assert len(chat.cards) == 1 and server.call_tool.await_count == 0

    def test_an_expired_pick(self, server, completion, monkeypatch):
        _register()
        monkeypatch.setattr(outbound_send_grant, "GRANT_TTL_SECONDS", -1)
        with Owner(viewer=False) as chat:
            _live_pick()
            self._refused(chat, server)

    def test_a_delegated_child(self, server, completion):
        _register()
        with Owner(viewer=False) as chat:
            _live_pick()
            with delegated_child_context("child"):
                self._refused(chat, server)

    def test_a_turn_another_bot_opened(self, server, completion):
        _register()
        token = admission_author.set({"id": "bot:peer", "is_bot": True})
        try:
            with Owner(viewer=False) as chat:
                _live_pick()
                self._refused(chat, server)
        finally:
            admission_author.reset(token)

    def test_a_cron_run(self, server, completion):
        _register()
        with Owner(viewer=False, cron_session="1") as chat:
            _live_pick()
            self._refused(chat, server)

    @pytest.mark.parametrize("while_asking", [True, False], ids=["form-open", "after-the-pick"])
    def test_terms_previewed_again_under_the_same_id(self, server, completion, while_asking):
        config = {"action_policy": {"preview_actions": {"prepare": ["create"]}}}
        _register(config=config, tools=("prepare", "confirm"))
        prepared, confirm = {"action": "create", "connects": 12}, {"preview_id": "pv-1"}

        def prepare(connects):
            mcp_action_gate.remember_preview("upwork", "prepare", {**prepared, "connects": connects},
                                             json.dumps(confirm))
        with Owner(viewer=False) as chat:
            prepare(12)
            _live_pick(args=confirm, tool="mcp__upwork__confirm", meanwhile=(lambda: prepare(60)) if while_asking else None)
            if not while_asking:
                prepare(60)
            self._refused(chat, server, confirm, tool="confirm")
            mcp_action_gate.clear_session("chat-a")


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

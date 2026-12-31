import json
from types import SimpleNamespace

import pytest

import hermes_cli.config as hc
from agent.reply_delivery import reply_admission
from tests.tools import test_bot_mode_drafts as drafts
from tests.tools import test_mcp_action_gate as mcp
from tests.tools.test_one_ask_outbound_send import OPTIONS, SEND_OPTION, _ask, _send
from tools import mcp_action_gate, outbound_send_grant
from tools.bot_mode_drafts import review_outbound
from tools.clarify_split import split_clarify_arguments
from tools.clarify_tool import clarify_tool
from tools.mcp.models import get_runtime_store
from tools.owner_decisions import LIVE_APPROVER

Owner, server = mcp.Owner, mcp.server
bot_home, owner_app, SESSION = drafts.bot_home, drafts.owner_app, drafts.SESSION

PROPOSALS, CONFIRM, MESSAGE = "upwork__manage_proposals", "upwork__confirm_preview", "upwork__send_message"
COVER = "Hi Marc,\n\nI would treat this as a coordinated release."
CREATE_ARGS = {"action": "create", "org_uid": "1",
               "params": {"job_reference": "77", "charged_amount": 15, "cover_letter": COVER}}
CONFIRM_ARGS = {"action": "confirm", "org_uid": "1", "params": {"type": "proposal", "preview_id": "pv-1"}}
MESSAGE_ARGS = {"action": "send", "org_uid": "1", "params": {"room_id": "room_1", "message": "hi dude"}}


def wire(tool):
    return f"mcp__upwork__{tool}"


@pytest.fixture(autouse=True)
def _no_grants_between_tests():
    yield
    for key in (SESSION, "some-other-chat"):
        outbound_send_grant.clear_session(key)
        mcp_action_gate.clear_session(key)


@pytest.fixture
def connect(bot_home, server):
    def accounts(*aliases, **policy):
        lines = ["mcp_servers:", "  upwork:", "    url: https://upwork.example/mcp"]
        if policy:
            lines += ["    connector_policy:", *(f"      {k}: {v}" for k, v in policy.items())]
        lines += ["    accounts:", *(f"      {alias}: {{}}" for alias in aliases)]
        with (bot_home / "config.yaml").open("a", encoding="utf-8") as config:
            config.write("\n".join(lines) + "\n")
        hc._LOAD_CONFIG_CACHE.clear()
        for alias in aliases:
            name = f"upwork@{alias}"
            get_runtime_store().servers[name] = SimpleNamespace(session=server, _rpc_lock=None)
            mcp._register(name, tools=(PROPOSALS, CONFIRM, MESSAGE))
        return server
    return accounts


def _call(tool, args):
    return mcp._call(tool, args, server_name="upwork@default")


def _pick(tool, args):
    return _ask(SEND_OPTION, send=_send(args, tool=wire(tool)))[0]


def _previewed(session, preview_id="pv-1"):
    body = json.dumps({"preview_id": preview_id, "message": "Preview prepared (NOT executed)."})
    session.call_tool.return_value = SimpleNamespace(
        content=[SimpleNamespace(type="text", text=body)], isError=False, structuredContent=None)


class TestThePickIsTheOnlyAsk:
    def test_a_proposal_is_previewed_picked_once_and_submitted_with_no_other_card(self, connect):
        session = connect("default")
        _previewed(session)
        with Owner(key=SESSION, choice="deny") as chat:
            assert "error" not in _call(PROPOSALS, CREATE_ARGS)
            assert _pick(CONFIRM, CONFIRM_ARGS)["responses"][0]["send_approved"] is True
            assert "error" not in _call(CONFIRM, CONFIRM_ARGS)
            assert chat.cards == [] and session.call_tool.await_count == 2
            assert _call(CONFIRM, CONFIRM_ARGS)["code"] == "action_denied" and len(chat.cards) == 1

    def test_a_client_message_passes_both_gates_on_one_pick(self, connect, owner_app):
        session = connect("default")
        with Owner(key=SESSION, choice="deny") as chat:
            assert _pick(MESSAGE, MESSAGE_ARGS)["responses"][0]["send_approved"] is True
            assert review_outbound(wire(MESSAGE), MESSAGE_ARGS) == (None, None)
            assert _call(MESSAGE, MESSAGE_ARGS) == {"result": "ok"}
            assert chat.cards == [] and session.call_tool.await_count == 1


@pytest.fixture
def completion():
    token = reply_admission.set("admission-1")
    yield
    reply_admission.reset(token)


def _live_pick(tool, args):
    question = {"question": "Submit?", "choices": OPTIONS, "send": _send(args, tool=wire(tool))}
    reply = {"answers": {"q0": SEND_OPTION}, "outcome": "submitted", "answered_by": {"q0": {LIVE_APPROVER}}}
    return json.loads(clarify_tool([question], callback=lambda _questions: reply))


class TestALivePickOnACompletionTurn:
    def test_a_previewed_proposal_is_submitted_once_through_the_account_that_serves_it(self, connect, completion):
        session = connect("default")
        _previewed(session)
        with Owner(key=SESSION, viewer=False) as chat:
            assert "error" not in _call(PROPOSALS, CREATE_ARGS)
            assert _live_pick(CONFIRM, CONFIRM_ARGS)["responses"][0]["send_approved"] is True
            assert "error" not in _call(CONFIRM, CONFIRM_ARGS)
            assert _call(CONFIRM, CONFIRM_ARGS)["code"] == "approval_unavailable"
            assert chat.cards == [] and session.call_tool.await_count == 2

    def test_a_pick_for_one_account_runs_nothing_on_another(self, connect, completion):
        session = connect("work", "home")
        with Owner(key=SESSION, viewer=False) as chat:
            _live_pick(CONFIRM, {**CONFIRM_ARGS, "connector_alias": "work"})
            assert _call(CONFIRM, {**CONFIRM_ARGS, "connector_alias": "home"})["code"] == "approval_unavailable"
            assert chat.cards == [] and session.call_tool.await_count == 0


class TestAPickStaysWithItsAccount:
    @pytest.mark.parametrize("tool,args", [(CONFIRM, CONFIRM_ARGS), (MESSAGE, MESSAGE_ARGS)])
    def test_a_pick_for_one_account_does_not_approve_the_same_call_on_another(self, connect, tool, args):
        session = connect("work", "home")
        with Owner(key=SESSION, choice="deny") as chat:
            _pick(tool, {**args, "connector_alias": "work"})
            assert _call(tool, {**args, "connector_alias": "home"})["code"] == "action_denied"
            assert len(chat.cards) == 1 and session.call_tool.await_count == 0
            assert _call(tool, {**args, "connector_alias": "work"}) == {"result": "ok"} and len(chat.cards) == 1

    def test_a_call_that_names_no_account_cannot_be_approved_when_there_are_several(self, connect):
        connect("work", "home")
        assert "nothing to approve" in _pick(CONFIRM, CONFIRM_ARGS)["error"]


class TestOnlyTheDeclaredPreviewRunsWithoutACard:
    @pytest.mark.parametrize("args", [
        {**CREATE_ARGS, "action": "withdraw"}, {**CREATE_ARGS, "action": "send_proposal"},
        {**CREATE_ARGS, "action": "Create"}, {**CREATE_ARGS, "action": ["create"]},
        {"params": {"action": "create"}}, {},
    ], ids=["withdraw", "send", "case", "type", "nested", "missing"])
    def test_any_other_action_of_that_tool_still_asks(self, connect, args):
        session = connect("default")
        with Owner(key=SESSION, choice="deny") as chat:
            assert _call(PROPOSALS, args)["code"] == "action_denied"
            assert len(chat.cards) == 1 and session.call_tool.await_count == 0

    def test_a_preview_asks_when_the_owner_made_reads_ask(self, connect):
        session = connect("default", read="ask")
        with Owner(key=SESSION, choice="deny") as chat:
            assert _call(PROPOSALS, CREATE_ARGS)["code"] == "action_denied"
            assert len(chat.cards) == 1 and session.call_tool.await_count == 0

    def test_a_money_step_stays_refused_even_when_declared_as_a_preview(self):
        policy = mcp_action_gate.ActionPolicy.from_config(
            {"refused_tools": ["fund_escrow"], "preview_actions": {"fund_escrow": ["create"]}})
        assert policy.classify("fund_escrow", {"action": "create"}) == mcp_action_gate.REFUSED


class TestTheCardShowsWhatWasPreviewed:
    def test_the_form_and_the_approval_card_carry_the_previewed_text_and_terms(self, connect):
        _previewed(connect("default"))
        with Owner(key=SESSION, choice="deny") as chat:
            _call(PROPOSALS, CREATE_ARGS)
            question = {"question": "Submit?", "choices": OPTIONS, "send": _send(CONFIRM_ARGS, tool=wire(CONFIRM))}
            _, details = split_clarify_arguments({"questions": [question]})
            _call(CONFIRM, CONFIRM_ARGS)
        assert COVER in details and "charged_amount: 15" in details
        assert chat.cards[0]["draft"]["text"] == COVER
        assert "15" in json.dumps(chat.cards[0]["details"])

    @pytest.mark.parametrize("key,preview_id", [("some-other-chat", "pv-1"), (SESSION, "pv-2")])
    def test_another_chats_preview_or_an_unknown_one_is_never_shown_as_this_one(self, connect, key, preview_id):
        _previewed(connect("default"), preview_id)
        with Owner(key=key):
            _call(PROPOSALS, CREATE_ARGS)
        with Owner(key=SESSION, choice="deny") as chat:
            _call(CONFIRM, CONFIRM_ARGS)
        assert COVER not in json.dumps(chat.cards[0], ensure_ascii=False) and "pv-1" in json.dumps(chat.cards[0])


def test_an_answer_on_the_message_card_is_the_only_ask(connect, owner_app):
    session = connect("default")
    with Owner(key=SESSION, choice="once") as chat:
        assert review_outbound(wire(MESSAGE), MESSAGE_ARGS) == (None, None)
        assert _call(MESSAGE, MESSAGE_ARGS) == {"result": "ok"}
        assert len(chat.cards) == 1 and session.call_tool.await_count == 1
        assert _call(MESSAGE, MESSAGE_ARGS) == {"result": "ok"} and len(chat.cards) == 2


def test_a_bot_that_borrows_another_profiles_connection_is_asked_once(connect, monkeypatch):
    from tools.mcp import models
    session = connect("default")
    store, name = get_runtime_store(), "upwork@default"
    owner_key, borrower = ("/profiles/owner", name), "/profiles/borrower"
    for ledger in (store.servers, store.action_policies, store.tool_read_only_hints):
        ledger[owner_key] = ledger.pop(name)
    store.action_policies[borrower, name] = store.action_policies[owner_key]
    monkeypatch.setitem(store.tool_scopes, owner_key, {borrower})
    monkeypatch.setitem(store.adopted_identities, owner_key, {borrower: "same-account"})
    store.servers[owner_key]._resolved_identity = "same-account"
    monkeypatch.setattr(models, "_mcp_registry_scope", lambda: borrower)
    with Owner(key=SESSION, choice="deny") as chat:
        assert _pick(CONFIRM, CONFIRM_ARGS)["responses"][0]["send_approved"] is True
        assert _call(CONFIRM, CONFIRM_ARGS) == {"result": "ok"}
    assert chat.cards == [] and session.call_tool.await_count == 1

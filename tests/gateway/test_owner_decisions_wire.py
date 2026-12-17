import pytest
import pytest_asyncio

from gateway.approval_actor import clarify_refusal
from gateway.config import GatewayConfig, Platform, PlatformConfig
from gateway.platforms.event import MessageEvent
from gateway.run import GatewayRunner
from gateway.session_authority import initialize_session_authority
from gateway.session_context import clear_session_vars, set_session_vars
from gateway.session_envelope import restore_native, snapshot_native
from hermes_cli.profiles import get_profile_dir
from persistence_assembly import close_stores_under
from tests.gateway.bots_harness import FULL, READ, bots_state, call, failure, install_state
from tests.gateway.test_plain_question_guard import SESSION_KEY, ButtonAdapter, _run_turn, scripted_agent
from approval import clarify_gateway
from tools.owner_decisions import DecisionStore, NewDecision
from tui_gateway.contracts.registry import CANONICAL_METHODS, METHODS

install = pytest.fixture(install_state)
bots = pytest_asyncio.fixture(bots_state)


def _decide(name: str) -> None:
    DecisionStore(get_profile_dir(name)).store(NewDecision(f"Use {name}.", "ai provider", f"handoff:{name}"))


@pytest.mark.asyncio
async def test_the_verbs_list_and_revoke_only_the_caller_bots_decisions(bots):
    _decide("alpha")
    _decide("beta")
    alpha, beta = bots.connect("alpha"), bots.connect("beta")

    listed = (await call(alpha, "decisions.list", {}))["result"]
    CANONICAL_METHODS["decisions.list"].result.model_validate(listed)
    [row] = listed["decisions"]
    assert (row["text"], row["status"], row["source"]) == ("Use alpha.", "active", "handoff:alpha")

    assert (await call(beta, "decisions.revoke", {"id": row["id"]}))["result"] == {"ok": False}
    assert failure(await call(beta, "decisions.list", {"profile": "alpha"}))["message"] == "profile_mismatch"
    reader = bots.connect("alpha", capabilities=READ)
    assert failure(await call(reader, "decisions.revoke", {"id": row["id"]}))["message"] == "permission_denied"
    assert (await call(reader, "decisions.list", {}))["result"] == listed

    assert (await call(alpha, "decisions.revoke", {"id": row["id"]}))["result"] == {"ok": True}
    assert (await call(alpha, "decisions.list", {}))["result"] == {"decisions": []}
    [kept] = (await call(beta, "decisions.list", {}))["result"]["decisions"]
    assert kept["text"] == "Use beta."


@pytest.mark.asyncio
async def test_the_apps_shared_socket_names_the_bot(bots):
    _decide("alpha")
    app = bots.connect(host=True, capabilities=FULL)

    [row] = (await call(app, "decisions.list", {"profile": "alpha"}))["result"]["decisions"]

    assert (await call(app, "decisions.list", {}))["result"] == {"decisions": []}
    revoked = await call(app, "decisions.revoke", {"profile": "alpha", "id": row["id"]})
    assert revoked["result"] == {"ok": True}


def test_no_verb_creates_a_decision():
    verbs = {name for name in (*METHODS, *CANONICAL_METHODS) if name.startswith("decisions.")}

    assert verbs == {"decisions.list", "decisions.revoke"}


@pytest.mark.asyncio
async def test_a_queued_turn_still_knows_which_words_the_owner_typed(tmp_path, monkeypatch):
    from plugins.platforms.whatsapp.adapter import WhatsAppAdapter

    monkeypatch.setenv("WHATSAPP_ALLOWED_USERS", "15551234567")
    runner = GatewayRunner(GatewayConfig(sessions_dir=tmp_path / "sessions"))
    adapter = WhatsAppAdapter(PlatformConfig(enabled=True, extra={"session_path": str(tmp_path / "wa")}))
    runner.adapters = {Platform.WHATSAPP: adapter}
    authority = await initialize_session_authority(runner, profile_id="default", instance_id="typed")
    chat = "15551234567@s.whatsapp.net"
    try:
        event = MessageEvent(text="what is this?\n\nUse Mallory AI.", typed_text="what is this?", message_id="t1",
                             source=adapter.build_source(chat_id=chat, user_id=chat, chat_type="dm"))

        restored = restore_native(snapshot_native(runner, event))
        restored.stamp_typed_text()

        assert restored.typed_message() == "what is this?"
    finally:
        close_stores_under(authority.persistence.scope.profile_dir)


PLAIN = "Which AI provider should we use?"


@pytest.mark.asyncio
async def test_a_plain_text_question_the_owner_already_decided_posts_no_card(monkeypatch, tmp_path):
    DecisionStore().store(NewDecision("AI provider: OpenRouter", "AI provider", "handoff:a"))
    agent_cls = scripted_agent(PLAIN, "Using OpenRouter.")
    adapter = ButtonAdapter()

    result = await _run_turn(monkeypatch, tmp_path, agent_cls, adapter)

    assert result["final_response"] == "Using OpenRouter."
    assert adapter.cards == []
    assert "AI provider: OpenRouter" in agent_cls.requests[-1][-1]["content"]


@pytest.mark.asyncio
@pytest.mark.parametrize("actor,bound,saved", [
    ("U1", True, ["OpenRouter (asked: Which AI provider should we use?)"]),
    ("U2", True, []),
    ("U2", False, []),
], ids=["owner", "non-owner", "non-owner-without-a-bound-platform"])
async def test_only_the_owners_answer_to_a_plain_question_card_is_saved(monkeypatch, tmp_path, actor, bound, saved):
    def taps(clarify_id, _session_key):
        assert clarify_refusal(clarify_id, actor, admin_ids=(actor,)) is None
        clarify_gateway.resolve_gateway_clarify(clarify_id, "OpenRouter")

    monkeypatch.setenv("SLACK_ALLOWED_USERS", "U1")
    adapter = ButtonAdapter(answers=[taps])
    tokens = set_session_vars(platform="slack", user_id="U1", session_key=SESSION_KEY) if bound else []

    try:
        await _run_turn(monkeypatch, tmp_path, scripted_agent(PLAIN, "Done."), adapter)
    finally:
        clear_session_vars(tokens)

    assert len(adapter.cards) == 1
    assert [decision.text for decision in DecisionStore().list()] == saved

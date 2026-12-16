import copy

import pytest

from tests.fixtures.bot_mentions import add_bot_profiles, install_fakes
from tests.waiting import wait_until
from tools import bot_live_delivery as mailbox
from bots import roster_probe as bot_mode_probe
from tools.message_agent_tool import FAN_OUT_MAX
from tui_gateway import server
from tui_gateway.prompt_mentions import InvalidMentions, Mentions, delivery_id, deliver_all

TYPED = "@Scribe can you review this with @coder?"
ADMITTED = {"jsonrpc": "2.0", "id": "r", "result": {"status": "streaming"}}


@pytest.fixture
def env(tmp_path, monkeypatch):
    home = tmp_path / ".hermes"
    home.mkdir()
    add_bot_profiles(home, ("scribe", "coder"))
    mention_env, release = install_fakes(monkeypatch, home)
    yield mention_env
    release.set()
    bot_mode_probe._reset_cache_for_tests()


def _deliver(env, bots, submission_id="sub-1", text=TYPED):
    return deliver_all(env.home, Mentions(tuple(bots)), text, session_id="s1", submission_id=submission_id)


def test_each_mentioned_bot_gets_the_typed_text_once_through_the_bot_to_bot_path(env):
    results = _deliver(env, ["scribe", "coder"])
    assert [(r.bot, r.status) for r in results] == [("scribe", "delivered"), ("coder", "delivered")]
    for bot in ("scribe", "coder"):
        (params,) = env.delivered_to(bot)
        assert TYPED in params["message"]
        assert params["id"] == delivery_id("sub-1", bot)
        assert params["author"]["id"] == "bot:default"
        assert params["message"].startswith("Message from 🤖 ")
    wait_until(lambda: len(env.waits) == 2)
    assert {kwargs["ledger_home"] for _home, _id, kwargs in env.waits} == {env.home}


def test_a_retry_under_the_same_submission_id_admits_each_bot_once(env):
    first = _deliver(env, ["scribe", "coder"])
    wait_until(lambda: len(env.waits) == 2)
    retry = _deliver(env, ["scribe", "coder"])
    assert [r.status for r in first] == [r.status for r in retry] == ["delivered", "delivered"]
    assert len(env.authority.records) == 2
    assert {params["id"] for _name, params in env.authority.calls} == {
        delivery_id("sub-1", "scribe"), delivery_id("sub-1", "coder")}
    assert len(env.waits) == 2


def test_another_submission_or_a_client_without_one_is_a_new_delivery(env):
    _deliver(env, ["scribe"], submission_id="sub-1")
    _deliver(env, ["scribe"], submission_id="sub-2")
    _deliver(env, ["scribe"], submission_id=None)
    _deliver(env, ["scribe"], submission_id=None)
    assert len({params["id"] for params in env.delivered_to("scribe")}) == 4


def test_an_id_off_the_roster_fails_alone(env):
    results = _deliver(env, ["ghost", "scribe"])
    assert [(r.bot, r.status) for r in results] == [("ghost", "failed"), ("scribe", "delivered")]
    assert env.delivered_to("ghost") == []


def test_the_hosts_own_id_is_never_a_delivery_target(env):
    assert [r.status for r in _deliver(env, ["default"])] == ["failed"]
    assert env.authority.calls == []


def test_an_install_that_is_not_bot_mode_managed_delivers_nothing(tmp_path, env):
    bare = tmp_path / "bare"
    bare.mkdir()
    results = deliver_all(bare, Mentions(("scribe",)), TYPED, session_id="s1", submission_id="sub-1")
    assert [r.status for r in results] == ["failed"]
    assert env.authority.calls == []


def test_an_unreachable_authority_is_offline(env, monkeypatch):
    def not_ready(profile_home):
        raise ValueError("profile authority is not ready")

    monkeypatch.setattr(mailbox, "find_canonical_live_owner", not_ready)
    assert [r.status for r in _deliver(env, ["scribe"])] == ["offline"]


def test_a_failing_authority_call_is_reported_not_raised(env):
    env.authority.failure = RuntimeError("authority crashed")
    assert [r.status for r in _deliver(env, ["scribe", "coder"])] == ["failed", "failed"]
    assert env.waits == []


def test_empty_text_is_not_delivered(env):
    assert [r.status for r in _deliver(env, ["scribe"], text="   ")] == ["failed"]
    assert env.authority.calls == []


def test_parse_keeps_distinct_ids_in_order_and_drops_the_hosts_own():
    parsed = Mentions.parse(["scribe", "default", "coder", "scribe"], self_id="default")
    assert parsed.bots == ("scribe", "coder")
    assert Mentions.parse(None, self_id="default").bots == ()


@pytest.mark.parametrize("raw", ["scribe", {"bot": "scribe"}, [1], [None], [""], ["@scribe"], ["a/b"], ["two words"],
                                 ["x" * 65], [["scribe"]]])
def test_parse_refuses_a_malformed_list(raw):
    with pytest.raises(InvalidMentions):
        Mentions.parse(raw, self_id="default")


def test_parse_caps_distinct_bots_at_the_fan_out_limit():
    ids = [f"bot{i}" for i in range(FAN_OUT_MAX)]
    assert len(Mentions.parse(ids + ids + ["default"], self_id="default").bots) == FAN_OUT_MAX
    with pytest.raises(InvalidMentions):
        Mentions.parse([*ids, "one-too-many"], self_id="default")


@pytest.fixture
def prompt_submit(env, monkeypatch):
    monkeypatch.setitem(server._sessions, "sid", {"profile_home": str(env.home)})
    state = {"outcome": ADMITTED, "calls": []}

    def submit(rid, params):
        state["calls"].append(params)
        return copy.deepcopy(state["outcome"])

    monkeypatch.setattr(server, "_submit_prompt", submit)
    handler = server._methods["prompt.submit"]
    return lambda **params: handler("r", {"session_id": "sid", "text": TYPED, **params}), state


def test_prompt_submit_reports_one_status_per_distinct_mentioned_bot(env, prompt_submit):
    submit, _state = prompt_submit
    reply = submit(mentions=["scribe", "ghost", "default", "scribe"], submission_id="sub-1")
    assert reply["result"]["status"] == "streaming"
    assert reply["result"]["mentions"] == [{"bot": "scribe", "status": "delivered"}, {"bot": "ghost", "status": "failed"}]
    assert len(env.delivered_to("scribe")) == 1


@pytest.mark.parametrize("status", ["streaming", "queued", "steered", "redirected"])
def test_every_admitted_status_hands_the_message_over(env, prompt_submit, status):
    submit, state = prompt_submit
    state["outcome"] = {"jsonrpc": "2.0", "id": "r", "result": {"status": status}}
    assert submit(mentions=["coder"])["result"]["mentions"] == [{"bot": "coder", "status": "delivered"}]


def test_a_retried_prompt_submit_delivers_once(env, prompt_submit):
    submit, _state = prompt_submit
    first = submit(mentions=["scribe"], submission_id="sub-9")
    second = submit(mentions=["scribe"], submission_id="sub-9")
    assert first["result"]["mentions"] == second["result"]["mentions"] == [{"bot": "scribe", "status": "delivered"}]
    assert len(env.authority.records) == 1


def test_a_refused_prompt_submit_delivers_nothing(env, prompt_submit):
    submit, state = prompt_submit
    state["outcome"] = {"jsonrpc": "2.0", "id": "r", "error": {"code": 4009, "message": "session busy"}}
    reply = submit(mentions=["scribe"])
    assert reply["error"]["code"] == 4009 and "result" not in reply
    assert env.authority.calls == []


def test_a_typed_stop_reply_delivers_nothing(env, prompt_submit):
    submit, state = prompt_submit
    state["outcome"] = {"jsonrpc": "2.0", "id": "r", "result": {"voice_stopped": True}}
    assert submit(mentions=["scribe"])["result"] == {"voice_stopped": True}
    assert env.authority.calls == []


@pytest.mark.parametrize("raw", ["scribe", [3], ["bad id"], [f"bot{i}" for i in range(FAN_OUT_MAX + 1)]])
def test_malformed_mentions_are_invalid_params_and_the_turn_is_not_submitted(env, prompt_submit, raw):
    submit, state = prompt_submit
    reply = submit(mentions=raw)
    assert reply["error"]["code"] == 4000 and reply["error"]["message"].startswith("invalid params for prompt.submit: mentions")
    assert state["calls"] == [] and env.authority.calls == []


def test_a_delivery_failure_never_fails_the_submit(env, prompt_submit):
    submit, _state = prompt_submit
    env.authority.failure = RuntimeError("authority crashed")
    reply = submit(mentions=["scribe"])
    assert reply["result"] == {"status": "streaming", "mentions": [{"bot": "scribe", "status": "failed"}]}


def test_without_mentions_nothing_is_delivered_and_the_result_is_unchanged(env, prompt_submit):
    submit, _state = prompt_submit
    assert submit() == ADMITTED
    assert submit(mentions=None) == ADMITTED
    assert env.authority.calls == []

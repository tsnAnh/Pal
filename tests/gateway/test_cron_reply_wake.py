"""A scheduled job's ``message_agent`` reply wakes the sender in its Bot Chat as a later turn,
through the real Bot Chat door; only the loopback authority dial and the inner delivery runner
are replaced."""

import asyncio
import json
import shlex
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from agent import bot_chain
from agent.turn_author import owner_authored
from gateway.response_filters import INTERNAL_NOTIFICATION_DISPLAY_KIND
from gateway.session_automation import pending_display_kind
from session_rules.automation import automation_descriptor
from tests.gateway.test_session_bot_retry import _settle_quietly
from tests.tools.test_bot_mode_dm import _FakeAgent, _capture_spawn, _fresh_probe_cache
from tools import bot_live_delivery, bot_mode_dm, bot_mode_dm_coordination

pytest_plugins = ["tests.gateway.test_session_bot_retry"]

JOB = {"id": "9526dbf9cf7c", "name": "Friction sweep"}
REPLY = "Build is green. Evidence: run 42."


@pytest.fixture(autouse=True)
def _fresh_chains():
    bot_chain._CHAINS.clear()
    yield
    bot_chain._CHAINS.clear()


@pytest.fixture
def world(bot, tmp_path, monkeypatch):
    """The sender is the fixture's own profile (real authority); the teammate's authority is faked."""
    for home in (bot.home, bot.home / "profiles" / "researcher"):
        home.mkdir(parents=True, exist_ok=True)
        (home / "profile.yaml").write_text("ui_meta:\n  hermes-bots:\n    shape: cloud\n", encoding="utf-8")
    dm_dir = tmp_path / "dm"
    dm_dir.mkdir()
    monkeypatch.setattr(bot_mode_dm, "_dm_dir", lambda: dm_dir)
    state = SimpleNamespace(bot=bot, wakes=[], refusals=0, reply=REPLY, spawned=_capture_spawn(monkeypatch),
                            sender=Path(bot.home).resolve())

    def owner_of(home):
        home = Path(home).resolve()
        session = bot.chat if home == state.sender else "local-bot"
        return dict(profile_home=str(home), session_id=session, canonical=True, lease_id="authority-1",
                    live_session_id=session)

    def door(home, params):
        from gateway.session_bot import deliver
        if Path(home).resolve() != state.sender:
            return dict(status="queued", delivery_id=params["id"], profile_home=str(home), session_id="local-bot",
                        message=params["message"], admission_id="adm", reply="")
        state.wakes.append(dict(params))
        if state.refusals:
            state.refusals -= 1
            raise bot_live_delivery.PreDialError("profile authority is not ready")
        return asyncio.run_coroutine_threadsafe(deliver(bot.connection, params), state.loop).result(10)

    def inner_runner(argv, **_kwargs):
        payload = {"outcome": "@researcher answered.", "status": "settled", "reply": state.reply,
                   "delivery_id": "a" * 64}
        return subprocess.CompletedProcess(argv, 0, stdout=json.dumps(payload) + "\n", stderr="")

    clock = {"now": 0.0}

    def sleep(seconds):
        clock["now"] += seconds

    monkeypatch.setattr(bot_live_delivery, "find_canonical_live_owner", owner_of)
    monkeypatch.setattr(bot_live_delivery, "authority_delivery", door)
    monkeypatch.setattr(bot_mode_dm_coordination, "subprocess", SimpleNamespace(
        run=inner_runner, DEVNULL=subprocess.DEVNULL, TimeoutExpired=subprocess.TimeoutExpired))
    monkeypatch.setattr(bot_mode_dm_coordination, "time", SimpleNamespace(
        monotonic=lambda: clock["now"], sleep=sleep))
    return state


async def _send_from_the_run(world):
    """The scheduled run's own call; returns the argv of the runner it left behind."""
    world.loop = asyncio.get_running_loop()
    agent = bot_mode_dm_coordination.mark_scheduled_run(_FakeAgent(world.sender, title=""), JOB)
    ack = json.loads(await asyncio.to_thread(
        bot_mode_dm.message_agent_tool, target="researcher", message="Report the build status.", agent=agent))
    assert ack["status"] == "queued", ack
    argv = shlex.split(world.spawned[-1]["command"])
    return argv[argv.index("--reply-wake"):]


def _rows(world):
    store = world.bot.authority.persistence
    return store.admissions.list(session_id=world.bot.chat, pending_only=False)


async def _wake(world, argv):
    code = await asyncio.to_thread(bot_mode_dm._delivery_main, argv)
    await _settle_quietly(world.bot)
    return code


@pytest.mark.asyncio
async def test_the_reply_wakes_the_sender_bot_chat_once_attributed_to_the_job(world):
    argv = await _send_from_the_run(world)
    assert _rows(world) == []
    spec = Path(argv[1]).read_text(encoding="utf-8")

    assert await _wake(world, argv) == 0
    Path(argv[1]).write_text(spec, encoding="utf-8")
    assert await _wake(world, argv) == 0

    [row] = _rows(world)
    assert row.request_id == "bot:" + world.wakes[0]["id"]
    message = world.wakes[0]["message"]
    assert 'from the scheduled job "Friction sweep"' in message and "not your user" in message
    assert "@researcher" in message and REPLY in message
    author = automation_descriptor(row.payload)["turn_author"]
    assert author == {"id": "cron-reply:9526dbf9cf7c", "name": "scheduled job Friction sweep", "is_bot": True,
                      "hops": 2}
    assert owner_authored(author, synthetic=False, platform="local", unattended=False) is False
    assert pending_display_kind(row.payload) == INTERNAL_NOTIFICATION_DISPLAY_KIND


@pytest.mark.asyncio
async def test_a_long_reply_is_admitted_and_the_owner_facing_answer_is_not_screened(world, monkeypatch):
    from tools.bot_live_delivery import read_delivery_result

    answer = "Anh ơi, bản dựng đã xanh, em đã kiểm tra kết quả."

    async def execute(authority, ref, row):
        return answer

    monkeypatch.setattr("gateway.session_finite.execute_finite_admission", execute)
    world.reply = "- check passed\n" * 1100
    argv = await _send_from_the_run(world)

    assert await _wake(world, argv) == 0

    assert len(world.wakes[0]["message"]) > 16200
    receipt = await asyncio.to_thread(read_delivery_result, world.sender, world.wakes[0]["id"])
    assert (receipt["status"], receipt["reply"]) == ("settled", answer)
    assert not list(world.sender.rglob("bot-dm-language.json"))


@pytest.mark.asyncio
async def test_a_sender_gateway_that_is_restarting_gets_the_same_delivery_again(world):
    argv = await _send_from_the_run(world)
    world.refusals = 3

    assert await _wake(world, argv) == 0

    assert len(world.wakes) == 4 and len({wake["id"] for wake in world.wakes}) == 1
    assert len(_rows(world)) == 1


@pytest.mark.asyncio
async def test_a_sender_that_never_comes_back_keeps_the_reply_in_the_runner_output(world, capsys):
    argv = await _send_from_the_run(world)
    world.refusals = 10_000

    assert await _wake(world, argv) == 1

    assert 1 < len(world.wakes) < 200
    assert REPLY in capsys.readouterr().out
    assert _rows(world) == []


@pytest.mark.asyncio
async def test_the_wake_spends_the_chain_like_a_chat_completion(world):
    argv = await _send_from_the_run(world)
    assert await _wake(world, argv) == 0
    author = automation_descriptor(_rows(world)[0].payload)["turn_author"]
    chat = SimpleNamespace(session_id="sender-bot-chat")

    bot_chain.on_turn_start(chat, author, None, "reply")
    bot_chain.on_turn_start(chat, author, None, "second reply")
    follow_up = bot_chain.admit_send(chat, ["bot:researcher"], "And the tests?")
    assert (follow_up.refusal, follow_up.envelope(), follow_up.notify_only) == (None, {"hops": 3}, set())

    bot_chain.on_turn_start(chat, None, "process_complete", "completion")
    assert "limit of 4" in bot_chain.admit_send(chat, ["bot:researcher"], "And the lint?").refusal

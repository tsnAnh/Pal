import asyncio
import json
import threading

import pytest

from gateway.session_bot import _result, deliver, recover_bot_deliveries
from gateway.session_results import admission_result
from tests.fixtures.bot_dm_translator import ENGLISH_PROSE, FAILED, MARKER, VIETNAMESE_PROSE, provider_down
from tests.gateway.test_session_bot_retry import KEY, _admissions, _settle_quietly
from tests.waiting import async_wait_until
from tools.bot_dm_language import COUNTER_FILE
from tools.bot_live_delivery import read_delivery_result

pytest_plugins = ["tests.gateway.test_session_bot_retry", "tests.fixtures.bot_dm_translator"]

ALPHA = {"id": "bot:alpha", "name": "alpha", "is_bot": True}
TRANSLATED = f"{MARKER.format('Vietnamese')}\n{ENGLISH_PROSE}"
OWNER_LINE = "Anh Ben ơi, chief hỏi cái giới hạn 4 session của em lấy từ đâu; em trả lời ngay, không đổi gì."
ENGLISH_REPLY = "The 4-session limit comes from max_sessions in config.yaml; no change needed."


def _answers(monkeypatch, bot, final, messages=None):
    async def execute(authority, ref, row):
        authority.pending_results[row["admission_id"]] = {"result": {
            "final_response": final, "messages": messages or [{"role": "assistant", "content": final}],
            "_messages_are_turn_suffix": True}, "usage": {}}
        return final

    monkeypatch.setattr("gateway.session_finite.execute_finite_admission", execute)


async def _deliver(bot, author=ALPHA):
    params = dict(id=KEY, profile="default", message="Message from 🤖 alpha (@alpha): status?")
    if author is not None:
        params["author"] = dict(author)
    return await deliver(bot.connection, params)


def _file(bot):
    return read_delivery_result(bot.home, KEY)


async def _published(bot):
    await async_wait_until(lambda: (_file(bot) or {}).get("status") == "settled", timeout=10,
                           what="the receipt to settle")
    await _settle_quietly(bot)
    return _file(bot)


@pytest.fixture
def held(translator):
    translator.gate = threading.Event()
    yield translator
    translator.gate.set()


async def _translating(translator):
    await async_wait_until(lambda: translator.calls, timeout=10, what="the translation call to start")


@pytest.mark.asyncio
async def test_a_reply_stays_pending_then_is_published_translated(bot, monkeypatch, held):
    _answers(monkeypatch, bot, VIETNAMESE_PROSE)
    await _deliver(bot)
    await _translating(held)

    for _ in range(5):
        pending = await _deliver(bot)
        assert (pending["status"], pending["reply"]) == ("claimed", ""), pending
        assert "reply_source" not in pending
    assert (_file(bot)["status"], _file(bot).get("reply", "")) == ("claimed", "")

    held.gate.set()
    receipt = await _published(bot)

    assert receipt["reply"] == TRANSLATED
    answer = await _deliver(bot)
    assert (answer["status"], answer["reply"]) == ("settled", TRANSLATED) and "reply_source" not in answer
    saved = admission_result(bot.authority.persistence, receipt["admission_id"])
    assert saved["result"]["final_response"] == VIETNAMESE_PROSE
    assert len(held.calls) == 1 and len(_admissions(bot)) == 1
    counters = json.loads((bot.home / COUNTER_FILE).read_text())
    assert (counters["reply_translated"], counters["rules"]) == (1, {"a": 1})


@pytest.mark.asyncio
async def test_a_restarted_owner_reuses_the_published_translation(bot, monkeypatch, translator):
    _answers(monkeypatch, bot, VIETNAMESE_PROSE)
    await _deliver(bot)
    await _published(bot)
    vars(bot.authority).pop("_bot_reply_translations")

    assert (await _deliver(bot))["reply"] == TRANSLATED
    await recover_bot_deliveries(bot.authority)
    await _settle_quietly(bot)

    assert _result(bot.authority, _file(bot))["reply"] == TRANSLATED
    assert _file(bot)["reply"] == TRANSLATED and len(translator.calls) == 1


@pytest.mark.asyncio
async def test_a_cancelled_translation_is_started_again_by_the_next_projection(bot, monkeypatch, held):
    _answers(monkeypatch, bot, VIETNAMESE_PROSE)
    await _deliver(bot)
    await _translating(held)
    tasks = list(bot.authority._bot_receipt_tasks)
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    held.gate.set()

    await recover_bot_deliveries(bot.authority)

    assert (await _published(bot))["reply"] == TRANSLATED


@pytest.mark.asyncio
async def test_a_peer_waiter_sleeps_until_the_translated_receipt_is_published(bot, monkeypatch, held):
    from gateway.platforms import api_server_bot_chat
    _answers(monkeypatch, bot, VIETNAMESE_PROSE)
    first = await _deliver(bot)
    await _translating(held)
    reads, receipt_of = [], api_server_bot_chat._receipt

    def counted(*args):
        reads.append(1)
        return receipt_of(*args)

    monkeypatch.setattr(api_server_bot_chat, "_receipt", counted)
    timed_out = await api_server_bot_chat.await_peer_receipt(bot.authority, dict(first), 0.2)
    assert (timed_out["status"], timed_out["reply"]) == ("claimed", "") and len(reads) <= 3, len(reads)
    stopped = await api_server_bot_chat.await_peer_receipt(bot.authority, dict(first), None, should_stop=lambda: True)
    assert stopped["status"] == "claimed"

    reads.clear()
    waiting = asyncio.create_task(api_server_bot_chat.await_peer_receipt(bot.authority, dict(first), None))
    await async_wait_until(lambda: reads, timeout=10, what="the waiter to read the receipt")
    held.gate.set()
    receipt = await asyncio.wait_for(waiting, 10)

    assert (receipt["status"], receipt["reply"]) == ("settled", TRANSLATED)
    assert _file(bot)["reply"] == TRANSLATED and len(reads) <= 3, len(reads)
    assert len(held.calls) == 1


@pytest.mark.asyncio
async def test_a_reply_whose_translation_fails_is_published_as_the_marked_original(bot, monkeypatch, translator):
    translator.answer = provider_down
    _answers(monkeypatch, bot, VIETNAMESE_PROSE)
    await _deliver(bot)

    assert (await _published(bot))["reply"] == f"{FAILED}\n{VIETNAMESE_PROSE}"
    await _deliver(bot)
    assert len(translator.calls) == 1
    assert json.loads((bot.home / COUNTER_FILE).read_text())["reply_failed"] == 1


@pytest.mark.asyncio
async def test_a_profile_scope_that_cannot_bind_still_publishes_the_original(bot, monkeypatch, translator):
    def refuse(_home):
        raise OSError("unreadable profile")

    monkeypatch.setattr("gateway.run._profile_runtime_scope", refuse)
    _answers(monkeypatch, bot, VIETNAMESE_PROSE)
    await _deliver(bot)

    assert (await _published(bot))["reply"] == f"{FAILED}\n{VIETNAMESE_PROSE}"


@pytest.mark.parametrize("final, author", [
    (ENGLISH_REPLY, ALPHA),
    (VIETNAMESE_PROSE, None),
    (VIETNAMESE_PROSE, {"id": "cron-reply:job", "name": "scheduled job", "is_bot": True, "hops": 2}),
], ids=["english", "owner-origin", "reply-wake"])
@pytest.mark.asyncio
async def test_english_owner_origin_and_reply_wake_answers_are_untouched(bot, monkeypatch, translator, final, author):
    _answers(monkeypatch, bot, final)
    await _deliver(bot, author=author)

    receipt = await _published(bot)

    assert receipt["reply"] == final and "reply_source" not in receipt
    assert not translator.calls and not (bot.home / COUNTER_FILE).exists()


TOOL_TURN = {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "terminal", "arguments": "{}"}}]}


def _reply_attempt(text):
    return {"role": "assistant", "content": "", "tool_calls": [{"function": {
        "name": "message_agent", "arguments": json.dumps({"target": "alpha", "message": text})}}]}


@pytest.mark.parametrize("final, messages, expected", [
    (f"{OWNER_LINE}\n{ENGLISH_REPLY}", None, ENGLISH_REPLY),
    (f"{OWNER_LINE}\n{ENGLISH_REPLY}",
     [TOOL_TURN, {"role": "assistant", "content": f"{OWNER_LINE}\n{ENGLISH_REPLY}"}], ENGLISH_REPLY),
    (OWNER_LINE, None, TRANSLATED),
    (f"{OWNER_LINE}\n{VIETNAMESE_PROSE}", [TOOL_TURN, {"role": "assistant", "content": f"{OWNER_LINE}\n{VIETNAMESE_PROSE}"}],
     TRANSLATED),
    ("Anh Ben, done.", None, ""),
    ("NO_REPLY", [_reply_attempt(VIETNAMESE_PROSE), {"role": "assistant", "content": "NO_REPLY"}], TRANSLATED),
], ids=["owner-line-toolless", "owner-line-before-english", "lone-vietnamese", "all-vietnamese",
        "lone-english-honorific", "forgotten-reply"])
@pytest.mark.asyncio
async def test_owner_lines_leave_only_english_payloads_and_vietnamese_answers_are_translated(
        bot, monkeypatch, translator, final, messages, expected):
    translator.answer = lambda _document: f"<translation>{ENGLISH_PROSE}</translation>"
    _answers(monkeypatch, bot, final, messages)
    await _deliver(bot)

    assert (await _published(bot))["reply"] == expected
    if messages and final == "NO_REPLY":
        assert "[no final reply; their last message this turn:]" in translator.documents[0]
    if final.endswith(f"\n{VIETNAMESE_PROSE}"):
        assert translator.documents == [final]

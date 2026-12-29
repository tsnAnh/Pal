"""A busy chat with a small context window and a summary call the test holds."""

import threading

from tests.fakes.busy_chat import busy_chat, first_line
from tests.fakes.fake_llm_provider import Error, Text, ToolCall
from tests.waiting import async_wait_until

_COMPRESSION = """compression:
  threshold_tokens: 30000
  protect_first_n: 0
  protect_last_n: 2
  prepare_ahead: false
  hygiene_hard_message_limit: {hard_limit}
"""
_BIG = " ".join(f"detail-{n}" for n in range(3000))
_SUMMARY_MARK = "summarization agent"


class SlowSummary:
    """The fake summary call: it answers only when released, or fails when told to."""

    def __init__(self, chat, *, fails=False, held_calls=None):
        self.release, self.asked, self.fails = threading.Event(), [], fails
        self.held_calls = held_calls
        chat.model.set_aux_responder(self)

    def __call__(self, record):
        wire = str(record["body"]["messages"])
        if _SUMMARY_MARK not in wire:
            return Text("title")
        self.asked.append(wire)
        if self.held_calls is None or len(self.asked) <= self.held_calls:
            self.release.wait(60)
        return Error(500) if self.fails else Text("## Active Task\nSUMMARY OF EARLIER TURNS")

    async def started(self, chat):
        await async_wait_until(lambda: self.asked, timeout=60, what="the summary call to start")


async def filled(chat, turns=4):
    for index in range(turns):
        chat.script[f"fill {index}"] = lambda asked, since: Text(_BIG, chunk_chars=4000)
        await chat.say(f"fill {index}")
        await async_wait_until(lambda: sum(_BIG.strip() in r for r in chat.replies) == index + 1, timeout=60,
                               what=f"fill {index} to be answered")
        await chat.idle()
    chat.script.clear()
    chat.adapter.sent.clear()
    getattr(chat, "frames", []).clear()


def pressure(chat, marker):
    """Report a full window for the request answering *marker*, and for the turns after it until compacted."""
    def tokens(body):
        wire = str(body["messages"])
        return 100_000 if marker in wire and "SUMMARY OF EARLIER TURNS" not in wire else 100
    chat.model.prompt_tokens_fn = tokens


def compacting_chat(monkeypatch, tmp_path, platform, *, hard_limit=5000):
    return busy_chat(monkeypatch, tmp_path, platform, extra_config=_COMPRESSION.format(hard_limit=hard_limit))


def work_survives_compaction(chat, name):
    """A compacted turn's newest user row carries the summary too, so the request is matched anywhere in it."""
    chat.script[f"work {name}"] = lambda asked, since: (
        Text(f"{name} finished") if any(m["role"] == "tool" for m in since)
        else ToolCall("terminal", {"command": chat.command(name), "timeout": 170}))


def asked_rows(chat, session_id=None):
    return [first_line(r) for r in chat.rows(session_id)
            if r["role"] == "user" and r["display_kind"] != "hidden" and not first_line(r).startswith("[")]


async def answered_within_two_seconds(chat, text="how are you"):
    asked = await chat.say(text)
    waited = await chat.reply(f"re: {text}", timeout=30) - asked
    print(f"WAITED {waited:.2f}s for {text!r}")
    assert waited < 2


def overflows_once(then):
    refused = []

    def respond(asked, since):
        if not refused:
            refused.append(True)
            return Error(400, "This model's maximum context length is 64000 tokens. "
                              "However, your messages resulted in 70000 tokens.")
        return then(asked, since)
    return respond

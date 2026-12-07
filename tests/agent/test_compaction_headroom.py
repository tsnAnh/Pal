"""A compaction leaves real headroom even when the rough estimate undercounts what the provider charges.

On a live 150K-trigger session the bytes/4 estimate priced the post-compaction request at 65-67K while the
provider's first confirmed prompt was 138-141K (2.1x), so each compaction landed at ~93% of the trigger and the
next one fired two minutes later. The fake provider below charges ``UNDERCOUNT`` times the rough estimate.
"""

import json
from unittest.mock import patch

import pytest

import agent.context_compressor as cc
from agent.context_compressor import ContextCompressor
from agent.model_metadata import estimate_request_tokens_rough

UNDERCOUNT = 2.0
TARGET_FRACTION = 0.6
CONTEXT = 200_000
GROWTH_CHARS = 1_200
QUIET_TURNS = 20
TAIL_BUDGET = 66_000


def _make() -> ContextCompressor:
    with patch.object(cc, "get_model_context_length", return_value=CONTEXT):
        comp = ContextCompressor(
            model="test/model", threshold_percent=0.50, protect_first_n=1, protect_last_n=3, quiet_mode=True,
        )
        _ = comp.context_length
    comp.tail_token_budget = TAIL_BUDGET
    return comp


def _words(seed: int, chars: int) -> str:
    return " ".join(f"w{(seed * 7919 + i * 104729) % 99991}" for i in range(chars // 7))[:chars]


def _round(turn: int) -> list[dict]:
    call_id = f"call_{turn}"
    return [
        {"role": "assistant", "content": None,
         "tool_calls": [{"id": call_id, "type": "function",
                         "function": {"name": "terminal", "arguments": json.dumps({"command": _words(-turn, 600)})}}]},
        {"role": "tool", "tool_call_id": call_id, "name": "terminal", "content": _words(turn, GROWTH_CHARS)},
    ]


def _fake_provider_prompt(messages: list[dict], undercount: float) -> int:
    return int(undercount * estimate_request_tokens_rough(messages))


class _Session:
    def __init__(self, monkeypatch, undercount: float = UNDERCOUNT) -> None:
        monkeypatch.setattr(cc, "call_llm", lambda **kw: {
            "choices": [{"message": {"content": "## Progress\nThe work so far."}, "finish_reason": "stop"}]})
        self.comp = _make()
        self.undercount = undercount
        self.messages = [{"role": "system", "content": _words(0, 12_000)}, {"role": "user", "content": "Do the job"}]
        self.compactions: list[dict] = []
        self.turn = 0

    def step(self) -> None:
        self.turn += 1
        self.messages.extend(_round(self.turn))
        real = _fake_provider_prompt(self.messages, self.undercount)
        self.comp.update_from_response({"prompt_tokens": real, "completion_tokens": 50})
        if not self.comp.should_compress(real):
            return
        compressed = self.comp.compress(self.messages, current_tokens=real)
        if compressed is self.messages or len(compressed) >= len(self.messages):
            return
        self.messages = compressed
        self.comp.last_compression_rough_tokens = estimate_request_tokens_rough(compressed)
        self.comp.last_prompt_tokens = -1
        self.comp.last_completion_tokens = 0
        self.comp.awaiting_real_usage_after_compression = True
        self.comp.record_completed_compaction()
        self.compactions.append({"turn": self.turn, "before": real,
                                 "after": _fake_provider_prompt(compressed, self.undercount)})

    def run_until(self, compactions: int, max_turns: int = 600) -> None:
        while len(self.compactions) < compactions and self.turn < max_turns:
            self.step()
        assert len(self.compactions) >= compactions, self.compactions


def test_the_scenario_overshoots_before_the_compressor_has_learned_the_undercount(monkeypatch):
    session = _Session(monkeypatch)
    session.run_until(1)
    assert session.compactions[0]["after"] > TARGET_FRACTION * session.comp.threshold_tokens, session.compactions


def test_a_compaction_after_an_overshoot_lands_at_or_under_the_target_fraction(monkeypatch):
    session = _Session(monkeypatch)
    session.run_until(2)
    threshold = session.comp.threshold_tokens
    assert session.compactions[1]["after"] <= TARGET_FRACTION * threshold, (threshold, session.compactions)


def test_an_undercounting_session_does_not_compact_again_within_twenty_turns(monkeypatch):
    session = _Session(monkeypatch)
    session.run_until(2)
    learned_at = session.compactions[1]["turn"]
    for _ in range(QUIET_TURNS):
        session.step()
    assert len(session.compactions) == 2, (learned_at, session.compactions)


def test_an_overcounting_estimate_never_widens_the_tail(monkeypatch):
    fresh, overcounted = _Session(monkeypatch).comp, _Session(monkeypatch, undercount=0.5).comp
    messages = [{"role": "system", "content": "s"}, {"role": "user", "content": "go"}]
    for turn in range(1, 80):
        messages.extend(_round(turn))
    start = fresh._align_boundary_forward(messages, fresh._protect_head_size(messages))
    overcounted.last_compression_rough_tokens = 10_000
    overcounted.awaiting_real_usage_after_compression = True
    overcounted.update_from_response({"prompt_tokens": 5_000, "completion_tokens": 10})
    assert overcounted._find_tail_cut_by_tokens(messages, start) == fresh._find_tail_cut_by_tokens(messages, start)


@pytest.mark.parametrize("real_over_rough", [2.0, 6.0])
def test_the_just_delivered_reply_survives_the_deepest_cut(monkeypatch, real_over_rough):
    session = _Session(monkeypatch)
    session.comp.last_compression_rough_tokens = 10_000
    session.comp.awaiting_real_usage_after_compression = True
    session.comp.update_from_response({"prompt_tokens": int(10_000 * real_over_rough), "completion_tokens": 10})
    messages = [{"role": "system", "content": "s"}, {"role": "user", "content": "go"}]
    for turn in range(1, 80):
        messages.extend(_round(turn))
    reply = "Done: the merge went through and the app is live."
    messages.append({"role": "assistant", "content": reply})
    compressed = session.comp.compress(messages, current_tokens=130_000)
    assert len(compressed) < len(messages)
    assert [m for m in compressed if m.get("role") == "assistant" and m.get("content") == reply]

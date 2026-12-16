"""A silence marker is protocol, never content: wherever it sits on its own line it never shows.

Live paths (streamed preview, final reply, queued first response, crash recovery, fake-adapter
egress) and reopened-transcript playback are asserted separately.
"""
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

import gateway.run as gateway_run
from gateway.config import GatewayConfig, Platform
from gateway.display_markers import display_text, owner_display_text
from gateway.response_filters import SilenceMarkerStreamHold, is_intentional_silence_response, strip_silence_marker_lines
from gateway.session import SessionSource
from tests.gateway.test_gateway_silence_tokens import _runner
from tests.gateway.test_pal_only_diagnostics import PalCapture, _turn, recovery
from tests.gateway.test_run_progress_topics import ProgressCaptureAdapter

real_loop = recovery.real_loop

MIXED = [
    ("NO_REPLY\nBooked for 3pm.", "Booked for 3pm."),
    ("Booked for 3pm.\n[SILENT]\nSee you there.", "Booked for 3pm.\nSee you there."),
    ("Booked for 3pm.\n\nNO_REPLY", "Booked for 3pm."),
    ("[SILENT] 👍\nBooked.\n静默\nDone.\nNO REPLY", "Booked.\nDone."),
]
PROSE = [
    "NO problem at all",
    "Say NO_REPLY when you are done",
    "Booked.\nNO_REPLYS are not a thing",
]
MARKER_ONLY = ["NO_REPLY", "[SILENT]\nNO_REPLY", "NO_REPLY\n\n[静默] 👍"]


@pytest.mark.parametrize("raw, shown", MIXED)
def test_standalone_markers_leave_mixed_replies(raw, shown):
    assert strip_silence_marker_lines(raw) == shown


@pytest.mark.parametrize("raw", PROSE)
def test_lookalike_prose_is_untouched(raw):
    assert strip_silence_marker_lines(raw) == raw


@pytest.mark.parametrize("raw", MARKER_ONLY)
def test_marker_only_replies_are_silence(raw):
    assert is_intentional_silence_response(raw)
    assert strip_silence_marker_lines(raw) == raw


@pytest.mark.parametrize("raw, shown", MIXED)
def test_playback_of_a_reopened_transcript_hides_them(raw, shown):
    assert display_text("assistant", raw) == shown
    assert owner_display_text("assistant", raw) == shown


@pytest.mark.parametrize("raw", MARKER_ONLY)
def test_playback_shows_no_marker_bubble(raw):
    assert display_text("assistant", raw) is None
    assert owner_display_text("assistant", raw) is None


def _streamed(chunks):
    hold, frames = SilenceMarkerStreamHold(), []
    for chunk in chunks:
        frames.append(hold.feed(chunk))
    frames.append(hold.finish())
    return frames


@pytest.mark.parametrize("raw, shown", MIXED + [(p, p) for p in PROSE[:2]] + [(m, "") for m in MARKER_ONLY])
@pytest.mark.parametrize("size", [1, 2, 3, 7])
def test_stream_preview_never_flashes_a_marker_at_any_chunk_boundary(raw, shown, size):
    frames = _streamed([raw[i:i + size] for i in range(0, len(raw), size)])
    seen = ""
    for frame in frames:
        seen += frame
        assert not any(is_intentional_silence_response(line) and line.strip() for line in seen.split("\n")), seen
        assert raw in PROSE or ("NO_RE" not in seen and "[SIL" not in seen), seen
    assert seen.strip() == shown


@pytest.mark.asyncio
@pytest.mark.parametrize("raw, shown", MIXED)
async def test_queued_first_response_drops_markers(raw, shown):
    runner = gateway_run.GatewayRunner(GatewayConfig())
    runner._deliver_queued_first_response = AsyncMock()
    source = SessionSource(platform=Platform.TELEGRAM, chat_id="c", chat_type="dm", user_id="u")
    turn_ctx = SimpleNamespace(
        session_key="k", stream_consumer_holder=[None], mute_notification_reply=False,
        persist_user_display_kind=None, reply_expected=None, source=source, _status_thread_metadata=None,
        event_message_id=None, inbound_message_id="m", run_generation=1)
    result = {"final_response": raw, "failed": False}
    await runner._run_agent_deliver_first_response(turn_ctx, None, result, result, None)
    assert runner._deliver_queued_first_response.await_args.args[0] == shown


@pytest.mark.parametrize("raw, shown", MIXED)
def test_crash_recovery_replays_prose_without_markers(monkeypatch, tmp_path, raw, shown):
    runner = _runner(monkeypatch, tmp_path)
    origin = SessionSource(platform=Platform.DISCORD, chat_id="c", chat_type="dm", user_id="u")
    history = [{"role": "user", "content": "q"}, {"role": "assistant", "content": raw, "timestamp": 100.0}]
    assert runner._crash_left_reply(history, 50.0, origin) == shown


@pytest.mark.asyncio
@pytest.mark.parametrize("raw, shown", MIXED)
@pytest.mark.parametrize("platform", [Platform.DISCORD, Platform.SLACK, Platform.LOCAL], ids=lambda p: p.value)
async def test_fake_adapter_outbound_payload_has_prose_and_no_marker(monkeypatch, tmp_path, request, platform, raw, shown):
    loop = request.getfixturevalue("real_loop")
    adapter = PalCapture() if platform is Platform.LOCAL else ProgressCaptureAdapter(platform=platform)
    sent = await _turn(monkeypatch, tmp_path, loop, adapter, platform, {}, [recovery._response(raw)])
    assert sent == [shown]


@pytest.mark.asyncio
@pytest.mark.parametrize("raw", MARKER_ONLY)
async def test_marker_only_output_sends_no_marker_bubble(monkeypatch, tmp_path, request, raw):
    loop = request.getfixturevalue("real_loop")
    adapter = ProgressCaptureAdapter(platform=Platform.DISCORD)
    sent = await _turn(monkeypatch, tmp_path, loop, adapter, Platform.DISCORD, {}, [recovery._response(raw)])
    assert sent == []

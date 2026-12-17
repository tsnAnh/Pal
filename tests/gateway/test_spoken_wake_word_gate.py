"""A spoken wake word admits a group voice note under ``require_mention`` + ``mention_patterns``
(opt-in ``voice_mention_patterns``; #102330). The text gate runs before speech-to-text, so a
captionless voice note could never match. The turn reuses the gate's transcript: one STT call.
"""

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from gateway.config import Platform, PlatformConfig
from gateway.platforms.event import MessageEvent, MessageType

OGG = b"OggS" + b"\x01" * 64
PATTERNS = [r"(?i)\bhermes\b"]


def _stt(transcript):
    calls = []

    def transcribe(path, _model=None, _source=None):
        calls.append(path)
        return {"success": True, "transcript": transcript, "provider": "fake"}
    return transcribe, calls


def _telegram(voice_mention_patterns):
    from plugins.platforms.telegram.adapter import TelegramAdapter
    extra = {"require_mention": True, "mention_patterns": PATTERNS, "allowed_chats": [], "allowed_topics": [],
             "group_allowed_chats": []}
    if voice_mention_patterns is not None:
        extra["voice_mention_patterns"] = voice_mention_patterns
    adapter = TelegramAdapter(PlatformConfig(enabled=True, token="***", extra=extra))
    adapter._bot = SimpleNamespace(id=999, username="hermes_bot")
    adapter._is_callback_user_authorized = lambda *_a, **_k: True
    adapter.handle_message = AsyncMock()
    return adapter


def _voice_note():
    async def download():
        return bytearray(OGG)

    async def get_file():
        return SimpleNamespace(file_path="voice/file_1.oga", download_as_bytearray=download)

    return SimpleNamespace(
        message_id=42, text=None, caption=None, entities=[], caption_entities=[], message_thread_id=None,
        is_topic_message=False, chat=SimpleNamespace(id=-100, type="group", title="G", is_forum=False),
        from_user=SimpleNamespace(id=111, full_name="Alice", first_name="Alice", is_bot=False),
        reply_to_message=None, date=None, media_group_id=None, sticker=None, photo=None, video=None,
        video_note=None, audio=None, document=None, forum_topic_created=None,
        voice=SimpleNamespace(file_id="v1", file_unique_id="uv1", duration=2, file_size=len(OGG), get_file=get_file))


@pytest.mark.asyncio
@pytest.mark.parametrize("opt_in,spoken,admitted", [
    (True, "hermes, what is on today", True),
    (True, "just chatting about lunch", False),
    (None, "hermes, what is on today", False),  # off by default: no STT for unaddressed notes
], ids=["wake-word", "no-wake-word", "not-opted-in"])
async def test_telegram_group_voice_note_wakes_on_the_spoken_wake_word(tmp_path, monkeypatch, opt_in, spoken, admitted):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    transcribe, calls = _stt(spoken)
    adapter = _telegram(opt_in)
    msg = _voice_note()
    with patch("speech.transcription.transcriber.transcribe_audio", side_effect=transcribe):
        await adapter._handle_media_message(SimpleNamespace(message=msg, update_id=1), SimpleNamespace())

    assert adapter.handle_message.await_count == (1 if admitted else 0)
    assert len(calls) == (0 if opt_in is None else 1)
    if admitted:
        event = adapter.handle_message.await_args.args[0]
        assert event.message_type == MessageType.VOICE and event.reply_expected is True
        assert len(event.media_urls) == 1 and event.media_types == ["audio/ogg"]


@pytest.mark.asyncio
async def test_telegram_spoken_gate_omits_mount_from_retry_logs(tmp_path, monkeypatch, caplog):
    from plugins.platforms.telegram import telegram_media_fetch

    monkeypatch.setattr(telegram_media_fetch, "FETCH_RETRY_DELAYS", (0, 0))
    adapter = _telegram(True)
    mount = tmp_path / "private-mount"
    adapter.config.extra["local_bot_api_root"] = str(mount)
    path = mount / "voice/file_1.oga"
    path.parent.mkdir(parents=True)
    path.write_bytes(OGG)
    msg = _voice_note()
    msg.voice.get_file = AsyncMock(return_value=SimpleNamespace(file_path="/server/123:example/voice/file_1.oga"))
    with patch("pathlib.Path.read_bytes", side_effect=PermissionError(13, "Permission denied", str(path))):
        await adapter._handle_media_message(SimpleNamespace(message=msg, update_id=1), SimpleNamespace())

    assert msg.voice.get_file.await_count == 3
    assert caplog.text.count("fetch failed on attempt") == 2
    assert mount.name not in caplog.text
    assert path.name not in caplog.text
    assert caplog.text.count("PermissionError") == 3


@pytest.mark.asyncio
async def test_telegram_spoken_gate_reads_mounted_voice_note(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    adapter = _telegram(True)
    adapter.config.extra["local_bot_api_root"] = str(tmp_path)
    (tmp_path / "voice").mkdir()
    (tmp_path / "voice/file_1.oga").write_bytes(OGG)
    msg = _voice_note()
    download = AsyncMock(side_effect=RuntimeError("not available over HTTP"))
    msg.voice.get_file = AsyncMock(return_value=SimpleNamespace(
        file_path="/server/123:example/voice/file_1.oga", download_as_bytearray=download))
    transcribe, calls = _stt("hermes, hello")
    with patch("speech.transcription.transcriber.transcribe_audio", side_effect=transcribe):
        await adapter._handle_media_message(SimpleNamespace(message=msg, update_id=1), SimpleNamespace())

    download.assert_not_awaited()
    assert len(calls) == 1
    adapter.handle_message.assert_awaited_once()


@pytest.mark.asyncio
async def test_the_turn_reuses_the_gate_transcript(tmp_path):
    """The runner's STT pass finds the gate's transcript by clip content (native admission
    re-captures the clip under a new path), so the provider is billed once."""
    from gateway.platforms.helpers import spoken_mention_clips
    from gateway.run_inbound_transcription import GatewayInboundTranscriptionMixin
    import re
    clip = tmp_path / "gate.ogg"
    clip.write_bytes(OGG)
    recaptured = tmp_path / "admitted.ogg"
    transcribe, calls = _stt("hermes, what is on today")
    with patch("speech.transcription.transcriber.transcribe_audio", side_effect=transcribe):
        assert await spoken_mention_clips([str(clip)], [re.compile(p) for p in PATTERNS]) == [str(clip)]
        recaptured.write_bytes(clip.read_bytes())
        runner = GatewayInboundTranscriptionMixin()
        runner.config = SimpleNamespace(stt_enabled=True)
        text, transcripts = await runner._enrich_message_with_transcription("", [str(recaptured)])

    assert calls == [str(clip)]
    assert transcripts == ["hermes, what is on today"] and text.startswith('"hermes, what is on today"')
    assert "gate.ogg" not in text  # the note is the turn's own, never the gate copy's


@pytest.mark.asyncio
async def test_disabled_stt_never_transcribes_at_the_gate_even_with_local_fallback(tmp_path, monkeypatch):
    """``stt.enabled: false`` is not a provider failure: the local fallback must not run either."""
    import re
    from gateway.platforms.helpers import spoken_mention_clips
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    (tmp_path / "config.yaml").write_text("stt:\n  enabled: false\n")
    clip = tmp_path / "gate.ogg"
    clip.write_bytes(OGG)
    local = []

    def fallback(path, _model=None):
        local.append(path)
        return {"success": True, "transcript": "hermes, what is on today", "provider": "local"}
    with patch("speech.transcription.transcriber.transcribe_audio_local_fallback", side_effect=fallback):
        assert await spoken_mention_clips([str(clip)], [re.compile(p) for p in PATTERNS]) == []
    assert local == []


@pytest.mark.asyncio
async def test_telegram_gate_transcribes_in_the_routed_profile(tmp_path, monkeypatch):
    """A shared bot's chat routed to another profile: the gate's STT runs in that profile's scope
    (its ``stt`` config and secrets), the scope the turn enters, never the receiving bot's."""
    import contextlib
    from hermes_constants import get_hermes_home, reset_hermes_home_override, set_hermes_home_override
    launch, routed = tmp_path / "launch", tmp_path / "routed"
    for home, enabled in ((launch, "false"), (routed, "true")):
        home.mkdir()
        (home / "config.yaml").write_text(f"stt:\n  enabled: {enabled}\n")
    monkeypatch.setenv("HERMES_HOME", str(launch))
    entered = []

    @contextlib.asynccontextmanager
    async def scope(source):
        entered.append(source.chat_id)
        token = set_hermes_home_override(str(routed))
        try:
            yield
        finally:
            reset_hermes_home_override(token)
    homes = []

    def transcribe(path, _model=None, _source=None):
        homes.append(str(get_hermes_home()))
        return {"success": True, "transcript": "hermes, what is on today", "provider": "fake"}
    adapter = _telegram(True)
    adapter.gateway_runner = SimpleNamespace(_async_profile_scope_for_source=scope,
                                             _profile_name_for_source=lambda *_a, **_k: None)
    with patch("speech.transcription.transcriber.transcribe_audio", side_effect=transcribe):
        await adapter._handle_media_message(SimpleNamespace(message=_voice_note(), update_id=1), SimpleNamespace())

    assert entered == ["-100"] and homes == [str(routed)]
    assert adapter.handle_message.await_count == 1


@pytest.mark.asyncio
async def test_the_gate_honours_the_runners_stt_setting(tmp_path, monkeypatch):
    """Legacy ``gateway.json`` ``stt_enabled: false`` turns STT off for the turn
    (``GatewayConfig.stt_enabled``); the gate reads that same value, so the note is never sent to STT."""
    import re
    from gateway.platforms.helpers import spoken_mention_clips
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    clip = tmp_path / "gate.ogg"
    clip.write_bytes(OGG)
    adapter = SimpleNamespace(gateway_runner=SimpleNamespace(config=SimpleNamespace(stt_enabled=False)))
    transcribe, calls = _stt("hermes, what is on today")
    with patch("speech.transcription.transcriber.transcribe_audio", side_effect=transcribe):
        assert await spoken_mention_clips([str(clip)], [re.compile(p) for p in PATTERNS], adapter=adapter) == []
    assert calls == []


@pytest.mark.asyncio
async def test_a_gate_transcript_never_crosses_profiles(tmp_path):
    """The same forwarded clip in a chat routed to another profile is transcribed with THAT profile's
    STT settings: the gate cache is keyed by profile as well as by clip content."""
    import re
    from gateway.platforms.helpers import spoken_mention_clips
    from gateway.run_inbound_transcription import GatewayInboundTranscriptionMixin
    from hermes_constants import reset_hermes_home_override, set_hermes_home_override
    clip = tmp_path / "gate.ogg"
    clip.write_bytes(OGG)
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    transcribe, calls = _stt("hermes, what is on today")
    runner = GatewayInboundTranscriptionMixin()
    runner.config = SimpleNamespace(stt_enabled=True)
    with patch("speech.transcription.transcriber.transcribe_audio", side_effect=transcribe):
        token = set_hermes_home_override(str(tmp_path / "a"))
        try:
            assert await spoken_mention_clips([str(clip)], [re.compile(p) for p in PATTERNS], keep=frozenset({str(clip)}))
        finally:
            reset_hermes_home_override(token)
        token = set_hermes_home_override(str(tmp_path / "b"))
        try:
            await runner._enrich_message_with_transcription("", [str(clip)])
        finally:
            reset_hermes_home_override(token)
    assert len(calls) == 2


@pytest.mark.asyncio
async def test_the_turn_notes_name_its_own_audio_never_the_gate_copy(tmp_path):
    """The gate caches transcript text only. A clip whose gate STT failed (the note admitted on
    another clip) is transcribed again by the turn, and every note is built from the turn's paths:
    the gate's copy is gone by then (native admission re-captures, a routed profile rehomes)."""
    import re
    from gateway.platforms.helpers import spoken_mention_clips
    from gateway.run_inbound_transcription import GatewayInboundTranscriptionMixin
    gate = [tmp_path / "gate_1.ogg", tmp_path / "gate_2.ogg"]
    gate[0].write_bytes(OGG)
    gate[1].write_bytes(OGG + b"2")
    calls = []

    def transcribe(path, _model=None, _source=None):
        calls.append(path)
        with open(path, "rb") as fh:
            if fh.read().endswith(b"2"):
                return {"success": False, "error": "provider down"}
        return {"success": True, "transcript": "hermes, what is on today", "provider": "fake"}
    runner = GatewayInboundTranscriptionMixin()
    runner.config = SimpleNamespace(stt_enabled=True)
    with patch("speech.transcription.transcriber.transcribe_audio", side_effect=transcribe), \
            patch("speech.transcription.transcriber.transcribe_audio_local_fallback", return_value={"success": False}):
        assert await spoken_mention_clips([str(p) for p in gate], [re.compile(p) for p in PATTERNS])
        turn = [tmp_path / "turn_1.ogg", tmp_path / "turn_2.ogg"]
        for src, dst in zip(gate, turn):
            dst.write_bytes(src.read_bytes())
            src.unlink()
        text, _ = await runner._enrich_message_with_transcription("", [str(p) for p in turn])

    assert calls[2:] == [str(turn[1])]
    assert "gate_" not in text and "turn_2.ogg" in text


@pytest.mark.asyncio
async def test_a_sender_the_runner_refuses_is_never_transcribed(tmp_path):
    """An open group forwards members the allowlist refuses; the runner refuses them only after the
    gate, so the gate asks the runner's own authorization first and never spends STT on them."""
    import re
    from gateway.platforms.helpers import spoken_mention_clips
    clip = tmp_path / "gate.ogg"
    clip.write_bytes(OGG)
    asked = []
    runner = SimpleNamespace(config=SimpleNamespace(stt_enabled=True),
                             _is_user_authorized_for_source=lambda src: asked.append(src.user_id) or False)
    adapter = SimpleNamespace(gateway_runner=runner, _canonicalize=lambda _src: None)
    transcribe, calls = _stt("hermes, what is on today")
    with patch("speech.transcription.transcriber.transcribe_audio", side_effect=transcribe):
        assert await spoken_mention_clips([str(clip)], [re.compile(p) for p in PATTERNS], adapter=adapter,
                                          source=SimpleNamespace(user_id="blocked")) == []
    assert asked == ["blocked"] and calls == []



"""Tests for the provider-agnostic streaming TTS backend (speech.synthesis.streaming).

No live audio or external network: the ElevenLabs/OpenAI SDKs are mocked, and the
xAI wire protocol runs against a loopback fake WebSocket server. Covers the
sentence chunker, the registry/resolver, provider availability and each
provider's chunked stream.
"""

import threading
from unittest.mock import MagicMock

import pytest

import speech.synthesis.streaming as ts


# ── SentenceChunker ──────────────────────────────────────────────────────


class TestSentenceChunker:
    def test_cuts_sentence_the_moment_its_boundary_arrives(self):
        c = ts.SentenceChunker()
        assert c.feed("This is the first full") == []
        assert c.feed(" sentence of it all. And") == ["This is the first full sentence of it all. "]
        assert c.flush() == ["And"]


    def test_think_blocks_are_stripped_even_across_deltas(self):
        c = ts.SentenceChunker()
        assert c.feed("<think>secret reason") == []
        assert c.feed("ing</think>The actual spoken answer. ") == ["The actual spoken answer. "]


    def test_paragraph_break_is_a_boundary(self):
        c = ts.SentenceChunker()
        assert c.feed("A paragraph without punctuation\n\nnext one") == [
            "A paragraph without punctuation\n\n"
        ]


# ── Interruption latch ───────────────────────────────────────────────────


class TestSpeechInterruptedLatch:
    def test_take_pops_and_reports_recent_barge(self):
        ts.mark_speech_interrupted()
        assert ts.take_speech_interrupted() is True
        assert ts.take_speech_interrupted() is False  # one-shot


    def test_stale_barge_expires(self, monkeypatch):
        ts.mark_speech_interrupted()
        at = ts._interrupted_at
        monkeypatch.setattr(ts.time, "monotonic", lambda: at + ts._INTERRUPT_TTL_S + 1)
        assert ts.take_speech_interrupted() is False


# ── Registry + resolver ──────────────────────────────────────────────────


def _register_fake(monkeypatch, name, available=True, chunks=(b"\x00\x00",)):
    class _Fake(ts.StreamingTTSProvider):
        sample_rate = 24000

        @staticmethod
        def available():
            return available

        def stream(self, text):
            yield from chunks

    monkeypatch.setitem(ts._REGISTRY, name, _Fake)
    return _Fake




def test_never_swaps_provider_for_streaming(monkeypatch):
    # A registered streamer must NOT be substituted when the user picked another
    # (non-streaming) provider — that would silently change their voice.
    _register_fake(monkeypatch, "elevenlabs")
    assert ts.resolve_streaming_provider({"provider": "edge"}) is None


# ── Built-in provider availability ───────────────────────────────────────


def test_elevenlabs_available_reflects_key(monkeypatch):
    # Key lookups now route through the provider-secret resolver
    # (config > env/.env > credential pool), not bare get_env_value.
    monkeypatch.setattr(ts, "_resolve_key", lambda env, pid: "key" if env == "ELEVENLABS_API_KEY" else "")
    assert ts.ElevenLabsStreamer.available() is True
    monkeypatch.setattr(ts, "_resolve_key", lambda env, pid: "")
    assert ts.ElevenLabsStreamer.available() is False


def test_openai_available_reflects_audio_key_resolution(monkeypatch):
    monkeypatch.setattr(ts, "_openai_config_api_key", lambda: "")
    monkeypatch.setattr(ts, "resolve_openai_audio_api_key", lambda: "voice-key")
    assert ts.OpenAIStreamer.available() is True
    monkeypatch.setattr(ts, "resolve_openai_audio_api_key", lambda: "")
    assert ts.OpenAIStreamer.available() is False
    # tts.openai.api_key from config.yaml counts too
    monkeypatch.setattr(ts, "_openai_config_api_key", lambda: "cfg-key")
    assert ts.OpenAIStreamer.available() is True


def test_openai_streamer_forwards_consent_attestation(monkeypatch):
    """The chunked path sends the same optional tts.openai body fields as the sync path (#99775);
    an unset key adds no extra_body so strict servers see an unchanged request."""
    captured = {}

    class _Response:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def iter_bytes(self):
            yield b"\x01\x00"

    class _StreamingCreate:
        @staticmethod
        def create(**kwargs):
            captured["create"] = kwargs
            return _Response()

    class _OpenAI:
        def __init__(self, **kwargs):
            self.audio = MagicMock()
            self.audio.speech.with_streaming_response = _StreamingCreate()

    monkeypatch.setattr(ts, "resolve_openai_audio_api_key", lambda: "env-key")
    monkeypatch.setattr("hermes_cli.config.get_env_value", lambda key, *args: None)
    monkeypatch.setattr("openai.OpenAI", _OpenAI)

    section = {"api_key": "k", "consent_attestation": "I have consent"}
    list(ts.OpenAIStreamer({"openai": section}, section).stream("hi"))
    assert captured["create"]["extra_body"] == {"consent_attestation": "I have consent"}

    list(ts.OpenAIStreamer({"openai": {"api_key": "k"}}, {"api_key": "k"}).stream("hi"))
    assert "extra_body" not in captured["create"]


def test_openai_streamer_prefers_configured_api_key(monkeypatch):
    captured = {}

    class _Response:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def iter_bytes(self):
            yield b"\x01\x00"

    class _StreamingCreate:
        @staticmethod
        def create(**kwargs):
            return _Response()

    class _OpenAI:
        def __init__(self, **kwargs):
            captured["client"] = kwargs
            self.audio = MagicMock()
            self.audio.speech.with_streaming_response = _StreamingCreate()

    monkeypatch.setattr(ts, "resolve_openai_audio_api_key", lambda: "env-key")
    monkeypatch.setattr("hermes_cli.config.get_env_value", lambda key, *args: None)
    monkeypatch.setattr("openai.OpenAI", _OpenAI)

    config = {
        "provider": "openai",
        "openai": {"api_key": "cfg-key", "base_url": "http://local-tts.example/v1"},
    }
    streamer = ts.resolve_streaming_provider(config)

    assert streamer is not None
    assert list(streamer.stream("Streaming test.")) == [b"\x01\x00"]
    assert captured["client"]["api_key"] == "cfg-key"


# ── Credential routing: resolve_provider_secret, never bare env ──────────




def test_xai_available_uses_oauth_credential_resolver(monkeypatch):
    import sys
    import types

    fake = types.ModuleType("hermes_cli.auth_xai")
    fake.resolve_xai_http_credentials = lambda **kw: {"api_key": "xai-key"}
    monkeypatch.setitem(sys.modules, "hermes_cli.auth_xai", fake)
    assert ts.XAIStreamer.available() is True
    fake.resolve_xai_http_credentials = lambda **kw: {"api_key": ""}
    assert ts.XAIStreamer.available() is False


def test_xai_streaming_prefers_explicit_api_key(monkeypatch):
    """Metered TTS 403s on the subscription OAuth bearer — the streaming path must
    resolve credentials with prefer_api_key=True like the sync path (#87045)."""
    import sys
    import types

    calls = []

    fake = types.ModuleType("hermes_cli.auth_xai")
    fake.resolve_xai_http_credentials = lambda **kw: calls.append(kw) or {"api_key": "k"}
    monkeypatch.setitem(sys.modules, "hermes_cli.auth_xai", fake)

    ts.XAIStreamer.available()
    assert calls and all(c.get("prefer_api_key") is True for c in calls)

    # The tts_tool availability probe (wired as _BUILTIN_REQUIREMENTS["xai"]) must
    # resolve key-first too, or a configured key still spends the OAuth pool (#113727).
    from tools import tts_tool

    calls.clear()
    assert tts_tool._xai_requirements() is True
    assert calls and all(c.get("prefer_api_key") is True for c in calls)

    # stream() resolves before websockets.connect; an empty key raises first.
    calls.clear()
    ws_fake = types.ModuleType("websockets")
    monkeypatch.setitem(sys.modules, "websockets", ws_fake)
    fake.resolve_xai_http_credentials = lambda **kw: calls.append(kw) or {"api_key": ""}
    streamer = ts.XAIStreamer({}, {"voice_id": "v"})
    with pytest.raises(RuntimeError, match="No xAI credentials"):
        list(streamer.stream("hi"))
    assert calls and calls[0].get("prefer_api_key") is True


# ── Gemini SSE parsing ────────────────────────────────────────────────────


def test_gemini_streamer_decodes_sse_pcm_chunks(monkeypatch):
    import base64
    import json as _json
    import sys
    import types

    pcm1, pcm2 = b"\x01\x00" * 40, b"\x02\x00" * 40

    def _event(pcm):
        return "data: " + _json.dumps({
            "candidates": [{"content": {"parts": [
                {"inlineData": {"data": base64.b64encode(pcm).decode()}}
            ]}}]
        })

    class _Resp:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def raise_for_status(self):
            pass

        def iter_lines(self, decode_unicode=True):
            yield _event(pcm1)
            yield ""  # SSE separator
            yield ": heartbeat"  # comment line
            yield _event(pcm2)

    captured = {}

    def _post(url, **kwargs):
        captured["url"] = url
        captured["params"] = kwargs.get("params")
        captured["headers"] = kwargs.get("headers")
        captured["stream"] = kwargs.get("stream")
        return _Resp()

    fake_requests = types.ModuleType("requests")
    fake_requests.post = _post
    monkeypatch.setitem(sys.modules, "requests", fake_requests)
    monkeypatch.setattr(ts, "_resolve_key", lambda env, pid: "g-key")

    streamer = ts.GeminiStreamer({}, {"voice": "Kore"})
    assert list(streamer.stream("Hello there.")) == [pcm1, pcm2]
    assert captured["params"]["alt"] == "sse"
    # The key must ride in the header: ``requests`` echoes the full URL
    # (query string included) into HTTPError messages, so a ``key=`` param
    # would land in logs on any 4xx/5xx.
    assert "key" not in captured["params"]
    assert captured["headers"]["x-goog-api-key"] == "g-key"
    assert captured["stream"] is True, "Gemini SSE must use a bounded streamed body"


# ── xAI WebSocket bridge ─────────────────────────────────────────────────


def _fake_xai_server(handler):
    """Serve ``handler`` on a loopback WS server; return (url, server)."""
    from websockets.sync.server import serve

    server = serve(handler, "127.0.0.1", 0)
    port = server.socket.getsockname()[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return f"ws://127.0.0.1:{port}/tts", server


@pytest.mark.parametrize("profile", ["alpha", "beta"])
def test_xai_stream_preserves_profile_and_delivers_before_completion(monkeypatch, tmp_path, profile):
    import base64
    import json
    from urllib.parse import parse_qs, urlsplit

    from agent.secret_scope import build_profile_secret_scope, reset_secret_scope, set_secret_scope
    from hermes_constants import reset_hermes_home_override, set_hermes_home_override

    home = tmp_path / profile
    home.mkdir()
    key = f"test-{profile}-key"
    (home / ".env").write_text(f"XAI_API_KEY={key}\n", encoding="utf-8")
    monkeypatch.setenv("XAI_API_KEY", "test-process-key")
    first_delivered = threading.Event()
    seen = {}
    pcm = b"\x01\x00" * 30

    def handler(ws):
        seen["path"] = ws.request.path
        seen["auth"] = ws.request.headers.get("Authorization")
        seen["messages"] = [json.loads(ws.recv()), json.loads(ws.recv())]
        ws.send(json.dumps({"type": "audio.delta", "delta": base64.b64encode(pcm).decode()}))
        if not first_delivered.wait(timeout=10):
            return
        ws.send(json.dumps({"type": "audio.delta", "delta": base64.b64encode(pcm).decode()}))
        ws.send(json.dumps({"type": "audio.done"}))

    url, server = _fake_xai_server(handler)
    home_token = set_hermes_home_override(home)
    secret_token = set_secret_scope(build_profile_secret_scope(home))
    try:
        section = {"streaming_url": url, "voice_id": "test-voice", "language": "test-language"}
        streamer = ts.XAIStreamer({}, section)
        chunks = streamer.stream("A sentence.")
        assert next(chunks) == pcm
        assert seen["auth"] == f"Bearer {key}"
        first_delivered.set()
        assert list(chunks) == [pcm]
        params = parse_qs(urlsplit(seen["path"]).query)
        assert params["voice"] == [section["voice_id"]]
        assert params["language"] == [section["language"]]
        assert params["sample_rate"] == [str(streamer.sample_rate)]
        assert params["codec"] == ["pcm"]
        assert seen["messages"] == [
            {"type": "text.delta", "delta": "A sentence."}, {"type": "text.done"},
        ]
    finally:
        first_delivered.set()
        reset_secret_scope(secret_token)
        reset_hermes_home_override(home_token)
        server.shutdown()


@pytest.mark.parametrize("outcome", ["error", "byte-cap"])
def test_xai_stream_reports_errors_and_bounds_received_audio(monkeypatch, outcome):
    import base64
    import json
    from websockets.exceptions import ConnectionClosed
    import hermes_cli.auth_xai

    monkeypatch.setattr(hermes_cli.auth_xai, "resolve_xai_http_credentials", lambda **kw: {"api_key": "test-key"})
    monkeypatch.setattr(ts, "_STREAM_SENTENCE_BYTE_CAP", 100)
    closed = threading.Event()

    def handler(ws):
        ws.recv()
        ws.recv()
        if outcome == "error":
            ws.send(json.dumps({"type": "error", "message": "example failure"}))
            return
        try:
            while True:
                ws.send(json.dumps({"type": "audio.delta", "delta": base64.b64encode(b"x" * 64).decode()}))
        except ConnectionClosed:
            closed.set()

    url, server = _fake_xai_server(handler)
    try:
        streamer = ts.XAIStreamer({}, {"streaming_url": url})
        if outcome == "error":
            with pytest.raises(RuntimeError, match="example failure"):
                list(streamer.stream("A sentence."))
        else:
            assert list(streamer.stream("A sentence.")) == [b"x" * 64]
            assert closed.wait(timeout=10)
    finally:
        server.shutdown()


# ── 16 MiB per-sentence stream cap ───────────────────────────────────────


def test_stream_cap_truncates_runaway_upstream(monkeypatch):
    monkeypatch.setattr(ts, "_STREAM_SENTENCE_BYTE_CAP", 100)

    def _endless():
        while True:
            yield b"\x00" * 64

    out = list(ts._capped(_endless(), "test"))
    assert len(out) == 1  # 64 ok, 128 > cap → stop
    assert sum(len(c) for c in out) <= 100


# ── #76466: honor the endpoint-reported PCM sample rate ────────────────────

class _FakeSpeechResponse:
    """Stand-in for the OpenAI SDK streaming response context manager."""

    def __init__(self, headers, chunks):
        self.headers, self._chunks = headers, chunks

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def iter_bytes(self):
        yield from self._chunks


def _patch_openai_speech(monkeypatch, headers):
    calls = []

    class _Speech:
        class with_streaming_response:
            @staticmethod
            def create(**kw):
                calls.append(kw)
                return _FakeSpeechResponse(headers, [b"\x01\x00" * 100])

    class _Client:
        def __init__(self, **kw):
            self.audio = MagicMock(speech=_Speech())

    import openai
    monkeypatch.setattr(openai, "OpenAI", _Client)
    return calls


def test_openai_streamer_learns_the_endpoint_reported_rate_while_streaming(monkeypatch):
    """Issue #76466: an OpenAI-compatible endpoint answering 44.1 kHz PCM (X-Audio-Sample-Rate)
    sets the streamer's rate, not the construction-time expectation."""
    _patch_openai_speech(monkeypatch, {"content-type": "audio/pcm", "x-audio-sample-rate": "44100"})
    streamer = ts.OpenAIStreamer({}, {"api_key": "sk-x", "pcm_sample_rate": "22050"})
    assert streamer.sample_rate == 22050

    assert b"".join(streamer.stream("One sentence.")) == b"\x01\x00" * 100
    assert streamer.sample_rate == 44100


@pytest.mark.parametrize(
    ("config", "headers", "expected"),
    [
        ({"pcm_sample_rate": "22050"}, {}, 22050),  # validated static expectation (PR #74021)
        ({"pcm_sample_rate": "bogus"}, {}, 24000),  # unparseable config falls back to the default
        ({}, {"content-type": "audio/pcm", "x-audio-sample-rate": "44100"}, 44100),
        ({}, {"content-type": "audio/L16; rate=16000"}, 16000),
        ({}, {"content-type": "audio/pcm"}, None),
    ],
)
def test_openai_pcm_sample_rate_resolution(config, headers, expected):
    """Issue #76466: static ``pcm_sample_rate`` is the pre-request expectation; the endpoint's
    response headers (explicit header or ``audio/L16; rate=``) are the post-request truth."""
    if headers:
        assert ts._sample_rate_from_headers(headers) == expected
    else:
        assert ts.OpenAIStreamer({}, {"api_key": "sk-x", **config}).sample_rate == expected


@pytest.mark.parametrize("tag", ["<think>", "<thinking>", "<THINK>", "<reasoning>"])
def test_flush_drops_unterminated_think_tail(tag):
    from speech.synthesis.streaming import SentenceChunker

    chunker = SentenceChunker()
    assert chunker.feed(f"The spoken part. {tag}half-formed reas") == []
    assert chunker.flush() == ["The spoken part."]


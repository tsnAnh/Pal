"""Voice / TTS JSON-RPC handlers and their process-global state (one mic, one speaker
per process). Bodies are rebound onto server.py's globals (method_ctx.bind_module), used bare.
"""

from __future__ import annotations

import contextlib
import os
import threading

from .method_ctx import HandlerRegistry, bind_module

_registry = HandlerRegistry()
method = _registry.method
_profile_scoped = _registry.profile_scoped


# ── Voice state: HERMES_VOICE / HERMES_VOICE_TTS are runtime-only env flags (never config.yaml)
# so a prior session can't auto-start REC.

_voice_sid_lock = threading.Lock()
_voice_event_sid: str = ""
# The transport that started the capture. A shared-owner (canonical) session is not in this process's
# ``_sessions``, so ``write_json`` cannot route its voice events by sid; they go to this caller instead.
_voice_event_transport: Optional[Transport] = None
# The session whose push-to-talk capture is live, and a generation that invalidates its callbacks
# when that session's voice mode goes off (a late transcript must not land after /voice off).
_voice_capture_sid: str = ""
_voice_capture_gen = 0


def _caller_transport():
    return current_transport() or _stdio_transport


def _voice_emit(event: str, payload: dict | None = None) -> None:
    """Emit toward the session that most recently turned voice on (empty sid = active session)."""
    with _voice_sid_lock:
        sid, transport = _voice_event_sid, _voice_event_transport
    _emit_on(transport, event, sid, payload)


def _emit_on(transport, event: str, sid: str, payload: dict | None) -> None:
    """``_emit`` with *transport* bound (``None``: keep the caller's)."""
    token = bind_transport(transport) if transport is not None else None
    try:
        _emit(event, sid, payload)
    finally:
        if token is not None:
            reset_transport(token)


def _voice_mode_enabled() -> bool:
    return os.environ.get("HERMES_VOICE", "").strip() == "1"


def _session_voice_enabled(session_id) -> bool:
    """Push-to-talk gate: a shared-owner local session's own gateway ``/voice`` mode (what Ink's
    ``/voice on`` sets through slash.exec, T9); the sidecar's env flag for its own sessions."""
    try:
        from gateway.session_config import local_voice_enabled
        held = local_voice_enabled(session_id)
    except ImportError:
        held = None
    return _voice_mode_enabled() if held is None else held


def _set_session_voice_off(session_id) -> bool:
    """Turn a shared-owner session's own voice mode off (spoken stop, no-speech limit); False when
    no owner in this process holds it (the sidecar's env flag is the state)."""
    try:
        from gateway.session_config import set_local_voice_mode
        return set_local_voice_mode(session_id, "off") is True
    except ImportError:
        return False


def _stop_session_voice_capture(session_id) -> None:
    """End *session_id*'s live capture (not another session's) and drop its late text callbacks."""
    global _voice_capture_gen
    with _voice_sid_lock:
        if not session_id or session_id != _voice_capture_sid:
            return
        _voice_capture_gen += 1
    with contextlib.suppress(Exception):
        from hermes_cli.voice import stop_continuous
        stop_continuous()


def _capture_live() -> bool:
    try:
        from hermes_cli.voice import is_continuous_active
    except ImportError:  # an older voice wrapper without the probe
        return False
    return bool(is_continuous_active())


def _voice_capture_callback(fn):
    """*fn* while the capture it was registered for is still current; a no-op once invalidated."""
    with _voice_sid_lock:
        gen = _voice_capture_gen

    def call(*args):
        with _voice_sid_lock:
            current = gen == _voice_capture_gen
        if current:
            fn(*args)
    return call


def _voice_tts_enabled() -> bool:
    return os.environ.get("HERMES_VOICE_TTS", "").strip() == "1"


def _end_voice_chat(*, stop_loop: bool, stop_tts: bool) -> None:
    """Flip voice + TTS off; optionally halt the continuous loop / cut live TTS (best-effort)."""
    os.environ["HERMES_VOICE"] = os.environ["HERMES_VOICE_TTS"] = "0"
    if stop_loop:
        with contextlib.suppress(Exception):
            from hermes_cli.voice import stop_continuous
            stop_continuous()
    if stop_tts:
        with contextlib.suppress(Exception):
            _tts_stream_stop(user_barge=False)


def _end_session_voice_chat(session_id, *, stop_loop: bool, stop_tts: bool) -> None:
    """A stop phrase (spoken, typed or full-duplex) ends *session_id*'s voice chat: a shared-owner
    session through its own mode (which ends only its capture); else the sidecar's env flags."""
    if not _set_session_voice_off(session_id):
        _end_voice_chat(stop_loop=stop_loop, stop_tts=stop_tts)
    elif stop_tts:
        with contextlib.suppress(Exception):
            _tts_stream_stop(user_barge=False)


def _tts_lease_async(lease: str, active: bool) -> None:
    """Acquire/release a TTS lease off the RPC thread (acquiring warms a local engine; must not
    block the toggle's reply). Best-effort."""
    def _run():
        try:
            from speech.synthesis.lifecycle import acquire_tts_lease, release_tts_lease
            (acquire_tts_lease if active else release_tts_lease)(lease)
        except Exception as e:
            logger.debug("voice: tts lease %s active=%s failed: %s", lease, active, e)
    from agent.memory_provider import spawn_context_thread
    spawn_context_thread(_run, name=f"tts-lease-{lease}").start()


def _running_sessions() -> list:
    with _sessions_lock:
        return [s for s in _sessions.values() if s.get("running")]


def _any_session_running() -> bool:
    """Voice busy-probe: silent captures during a long turn don't count toward the no-speech limit."""
    try:
        return bool(_running_sessions())
    except Exception:
        return False


# ── Streaming TTS: one pipeline per process (one speaker); a new turn's pipeline barges in on
# the previous. Token deltas feed a sentence-buffering consumer (stream_tts_to_speaker).

_tts_stream_lock = threading.Lock()
_tts_stream_state: Optional[dict] = None


def _tts_stream_begin() -> Optional[queue.Queue]:
    """Start a per-turn streaming TTS consumer; None when TTS can't stream."""
    if not _voice_tts_enabled():
        return None
    try:
        from tools.tts_tool import check_tts_requirements
        from speech.synthesis.speaker import stream_tts_to_speaker
        if not check_tts_requirements():
            return None
    except Exception:
        return None
    _tts_stream_stop()
    from agent.memory_provider import spawn_context_thread
    text_queue: queue.Queue = queue.Queue()
    stop, done = threading.Event(), threading.Event()
    spawn_context_thread(stream_tts_to_speaker, name="voice-tts-stream", args=(text_queue, stop, done)).start()
    global _tts_stream_state
    with _tts_stream_lock:
        _tts_stream_state = {"stop": stop, "done": done}
    return text_queue


def _tts_stream_stop(user_barge: bool = True) -> None:
    """Cut in-flight streaming TTS and every ``voice.tts`` reply being read (a shared-gateway TUI
    speaks through that RPC). *user_barge* latches the interruption for the next turn's model note;
    ``False`` for mode changes (/voice off)."""
    global _tts_stream_state
    with _tts_stream_lock:
        state, _tts_stream_state = _tts_stream_state, None
    with _fd_listener_lock:  # ty: ignore[unresolved-reference]  # rebound onto server.py globals
        reading = [stop for stop, done in _fd_speak_pipelines if not done.is_set()]  # ty: ignore[unresolved-reference]  # rebound onto server.py globals
    if state is None and not reading:
        return
    for stop in reading:
        stop.set()
    if user_barge and (reading or not state["done"].is_set()):
        import traceback
        from speech.synthesis.streaming import mark_speech_interrupted
        logger.debug("TTS CUT: _tts_stream_stop(user_barge=True) — new turn or "
                     "interrupt cutting in-flight TTS\n%s", "".join(traceback.format_stack()))
        mark_speech_interrupted()
    if state is not None:
        state["stop"].set()
    with contextlib.suppress(Exception):
        from speech.voice.mode import stop_playback
        stop_playback()


def _voice_cfg_dict() -> dict:
    """Shape-safe ``voice:`` block (no deep-merged defaults: any YAML shape possible; bad → {}).

    ``_load_cfg()`` does not deep-merge DEFAULT_CONFIG, so both the root AND ``voice`` may be any YAML
    scalar / list / None. A hand-edit like ``voice: true`` or a malformed top-level config that parses to a
    scalar would otherwise break ``.get("…")`` and take every ``voice.*`` branch down with it (review
    round-3..7 review on 19835). Coerce through ``isinstance`` at every level so malformed config falls back
    to an empty dict instead of crashing /voice. See #19835.
    """
    cfg = _load_cfg()
    voice_cfg = cfg.get("voice") if isinstance(cfg, dict) else None
    return voice_cfg if isinstance(voice_cfg, dict) else {}


def _voice_cfg_number(value, default):
    """Numeric config value, else *default*; bool excluded (``silence_threshold: true`` ≠ 1)."""
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else default


def _voice_status_payload(**extra) -> dict:
    """``{enabled, record_key, tts, **extra}``: record_key (default ``ctrl+b``) rides every voice.toggle
    branch so a tts toggle never resets a custom binding."""
    record_key = _voice_cfg_dict().get("record_key")
    record_key = record_key if isinstance(record_key, str) and record_key else "ctrl+b"
    return {"enabled": _voice_mode_enabled(), "record_key": record_key, "tts": _voice_tts_enabled(), **extra}


@method("gateway.capabilities")
def _(rid, params: dict) -> dict:
    """What THIS BUILD enforces (a client withholds unless advertised), sourced from the enforcing
    module, never config: a believed-but-absent capability is worse. ``resumed_handshake`` is read
    from the CONNECTION's own transport — the authority answers ``client.hello``, so a socket
    without one says False rather than advertising a fold that would answer -32601."""
    from hermes_cli.active_sessions import PER_SESSION_EXCLUSIVE_SUBMIT
    return _ok(rid, {"per_session_exclusive_submit": bool(PER_SESSION_EXCLUSIVE_SUBMIT),
                     "resumed_handshake": bool(getattr(_caller_transport(), "has_session_authority", False))})


@method("client.capabilities")
def _(rid, params: dict) -> dict:
    """What the calling client handles. ``server_requests: true`` marks this connection as one that answers
    server→client requests; a WebSocket client that never sends it gets every such request failed fast
    instead of stalling the agent for the deadline (#112548). The application (and its answer) is the
    shared ``connection_capabilities`` seam — ``client.hello`` applies the same declaration on its fold."""
    from tui_gateway.connection_capabilities import ClientCapabilitiesRefused, apply_client_capabilities
    try:
        return _ok(rid, apply_client_capabilities(_caller_transport(), params))
    except ClientCapabilitiesRefused as exc:
        return _err(rid, 4001, str(exc))


@method("client.activity")
def _(rid, params: dict) -> dict:
    """Whether the user is at the calling client, for the sessions it shows (gateway/session_presence.py).
    A transport that keeps no presence accepts it and keeps nothing."""
    from gateway.session_presence import report
    if problem := report(_caller_transport(), params):
        return _err(rid, 4001, problem)
    return _ok(rid, {})


@method("ping")
def _(rid, params: dict) -> dict:
    """Cheapest liveness probe, answered on the WS reader thread (works while every agent is mid-turn)
    so the desktop can tell a half-open socket after sleep/wake."""
    return _ok(rid, {"pong": True})


def _voice_toggle_status(rid, params: dict) -> dict:
    # Mirrors CLI _show_voice_status: STT/TTS availability tells the user WHY voice isn't
    # working; record_key lets the TUI bind and display the shortcut.
    payload = _voice_status_payload()
    try:
        from speech.voice.mode import check_voice_requirements
        reqs = check_voice_requirements(list_devices=True)
        payload.update({k: bool(reqs.get(k)) for k in ("available", "audio_available", "stt_available")},
                       details=reqs.get("details") or "")
    except Exception as e:
        # Optional transcription deps — /voice status must always answer.
        logger.warning("voice.toggle status: requirements probe failed: %s", e)
    return _ok(rid, payload)


def _voice_toggle_mode(rid, params: dict) -> dict:
    enabled = params.get("action") == "on"
    os.environ["HERMES_VOICE"] = "1" if enabled else "0"
    stop_hint = ""
    if enabled:
        # Spoken-stop hint for the client; sourced from voice.stop_phrases, empty when disabled.
        with contextlib.suppress(Exception):
            from speech.voice_mode_transcript import voice_stop_hint
            stop_hint = voice_stop_hint()
        # Speech output already on → warm the engine now, not on the first reply.
        if _voice_tts_enabled():
            _tts_lease_async("tui:voice-tts", True)
        # CLI parity (_enable_voice_mode): voice.auto_tts turns speech output on with the mode.
        elif is_truthy_value(_voice_cfg_dict().get("auto_tts"), default=False):  # ty: ignore[unresolved-reference]  # rebound onto server.py globals
            _set_voice_tts(True)
    else:
        # The continuous loop holds the microphone; tear it down with the mode.
        try:
            from hermes_cli.voice import stop_continuous
            stop_continuous()
        except ImportError:
            pass
        except Exception as e:
            logger.warning("voice: stop_continuous failed during toggle off: %s", e)
        _set_voice_tts(False)  # TTS is toggled independently later
    return _ok(rid, _voice_status_payload(stop_hint=stop_hint))


def _set_voice_tts(on: bool) -> None:
    """Flip TTS; off silences live speech. The lease pre-loads the engine (on) / releases it (off)."""
    os.environ["HERMES_VOICE_TTS"] = "1" if on else "0"
    if not on:
        _tts_stream_stop(user_barge=False)
    _tts_lease_async("tui:voice-tts", on)


def _voice_toggle_tts(rid, params: dict) -> dict:
    if not _voice_mode_enabled():
        return _err(rid, 4014, "enable voice mode first: /voice on")
    _set_voice_tts(not _voice_tts_enabled())
    return _ok(rid, _voice_status_payload())


_VOICE_TOGGLE_ACTIONS = {
    "status": _voice_toggle_status, "on": _voice_toggle_mode, "off": _voice_toggle_mode,
    "tts": _voice_toggle_tts}


@method("voice.toggle")
@_profile_scoped
def _(rid, params: dict) -> dict:
    """CLI parity for ``/voice``: ``status``; ``on``/``off`` flip voice *mode* (off also tears
    down the continuous loop); ``tts`` toggles speech output (requires mode on)."""
    action = params.get("action", "status")
    handler = _VOICE_TOGGLE_ACTIONS.get(action) if isinstance(action, str) else None
    if handler is None:
        return _err(rid, 4013, f"unknown voice action: {action}")
    return handler(rid, params)


def _vr_transcript(payload: dict) -> None:
    _voice_emit("voice.transcript", payload)


def _vr_on_stop_phrase(t):
    # A SPOKEN bare stop phrase: end the chat like /voice off and emit a distinct signal so
    # clients end the conversation instead of treating it as a no-speech timeout.
    _end_session_voice_chat(_voice_capture_sid, stop_loop=False, stop_tts=True)
    _vr_transcript({"stop_phrase": True, "text": t})


def _vr_on_silent_limit():
    _set_session_voice_off(_voice_capture_sid)
    _vr_transcript({"no_speech_limit": True})


def _vr_on_status(state):
    _voice_emit("voice.status", {"state": state})


@method("voice.record")
@_profile_scoped
def _(rid, params: dict) -> dict:
    """VAD-bounded push-to-talk. ``start`` emits ``voice.transcript`` when silence stops the
    capture; ``stop`` forces transcription. Three silent captures emit ``no_speech_limit``."""
    action = params.get("action", "start")
    if action not in {"start", "stop"}:
        return _err(rid, 4019, f"unknown voice action: {action}")
    transport = _caller_transport()
    try:
        global _voice_event_sid, _voice_event_transport, _voice_capture_sid
        if action == "start" and not _session_voice_enabled(params.get("session_id")):
            return _err(rid, 4015, "voice mode is off — enable with /voice on")
        sid = params.get("session_id") or ""
        if _voice_capture_sid and sid != _voice_capture_sid and _capture_live():
            return _err(rid, 4016, "voice capture is busy in another session")
        with _voice_sid_lock:
            _voice_event_sid = sid or _voice_event_sid
            _voice_event_transport = transport
        if action == "stop":
            from hermes_cli.voice import stop_continuous
            stop_continuous(force_transcribe=True)
            return _ok(rid, {"status": "stopped"})
        # PTT barge-in (#40010): arming the mic cuts in-flight TTS so a stale
        # reply can't talk over the user — mirrors the CLI record-key handler.
        # user_barge=True also marks the speech interrupted for the next turn's
        # model note, and stop_playback() releases the file player.
        _tts_stream_stop(user_barge=True)
        from hermes_cli.voice import start_continuous
        # Busy probe holds the no-speech counter during long agent turns; safe to re-register every
        # start (older wrappers lack the setter).
        with contextlib.suppress(Exception):
            from hermes_cli.voice import set_voice_busy_probe
            set_voice_busy_probe(_any_session_running)
        # Shape-safe: malformed voice YAML falls back to documented defaults; an explicit numeric
        # max_recording_seconds <= 0 disables the cap (0.0).
        # Shape-safe lookups: malformed ``voice:`` YAML (bool/scalar/list) must not crash /voice with a 5025
        # — fall back to VAD defaults. Exclude ``bool`` from the numeric check since Python's bool is a
        # subclass of int — a hand-edit like ``silence_threshold: true`` would otherwise forward as ``1``
        # instead of falling back to the documented 200 / 3.0 defaults (review round-12 on #19835).
        voice_cfg = _voice_cfg_dict()
        max_rec = _voice_cfg_number(voice_cfg.get("max_recording_seconds"), 120.0)
        live = _voice_capture_callback
        started = start_continuous(
            on_transcript=live(lambda t: _vr_transcript({"text": t})), on_status=_vr_on_status,
            on_silent_limit=live(_vr_on_silent_limit),
            silence_threshold=_voice_cfg_number(voice_cfg.get("silence_threshold"), 200),
            silence_duration=_voice_cfg_number(voice_cfg.get("silence_duration"), 3.0),
            auto_restart=False, max_recording_seconds=max_rec if max_rec > 0 else 0.0,
            on_stop_phrase=live(_vr_on_stop_phrase),
            on_partial=live(lambda t: _voice_emit("voice.partial", {"text": t})))
        if started is not False:
            with _voice_sid_lock:
                _voice_capture_sid = sid
        return _ok(rid, {"status": "busy" if started is False else "recording"})
    except Exception as e:
        if isinstance(e, ImportError):
            return _err(rid, 5025, "voice module not available — install audio dependencies")
        return _err(rid, 5025, str(e))


@method("voice.tts")
@_profile_scoped
def _(rid, params: dict) -> dict:
    if params.get("stop"):  # the client turned its read-aloud off: the reply being read stops too
        _tts_stream_stop(user_barge=False)
        return _ok(rid, {"status": "stopped"})  # ty: ignore[unresolved-reference]  # rebound onto server.py globals
    text = params.get("text", "")
    if not text:
        return _err(rid, 4020, "text required")
    try:
        import hermes_cli.voice
    except Exception as e:
        return _err(rid, 5026, "voice module not available" if isinstance(e, ImportError) else str(e))
    from agent.memory_provider import spawn_context_thread
    spawn_context_thread(_speak_text_with_barge, name="voice-tts-rpc", args=(text,)).start()  # ty: ignore[unresolved-reference]  # rebound onto server.py globals
    return _ok(rid, {"status": "speaking"})


def register(server) -> None:
    bind_module(globals(), server, skip=("_",))

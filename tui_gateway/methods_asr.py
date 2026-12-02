"""``asr.*``: speech-to-text through the bot's ChatGPT sign-in. Bodies are rebound onto server.py's globals
(method_ctx.bind_module) and reference them bare."""

import logging

from .method_ctx import HandlerRegistry, bind_module

logger = logging.getLogger(__name__)
_registry = HandlerRegistry()
method = _registry.method
_profile_scoped = _registry.profile_scoped

_ASR_FAILED = 5330


def _asr(rid, action):
    from tui_gateway import codex_asr
    try:
        return _ok(rid, action(codex_asr))
    except codex_asr.AsrError as exc:
        return _err(rid, _ASR_FAILED, exc.message, {"code": exc.code, "retryable": exc.retryable})
    except Exception as exc:  # health: allow BLE001 -- no exc_info on purpose: a library error can echo request details
        logger.error("asr RPC failed (%s)", type(exc).__name__)
        return _err(rid, _ASR_FAILED, "Speech-to-text isn't available right now. Try again in a moment.",
                    {"code": codex_asr.FAILED, "retryable": True})


@method("asr.status")
@_profile_scoped
def _(rid, params: dict) -> dict:
    return _asr(rid, lambda asr: asr.status())


@method("asr.signin.start")
@_profile_scoped
def _(rid, params: dict) -> dict:
    return _asr(rid, lambda asr: asr.sign_in_start())


@method("asr.signin.poll")
@_profile_scoped
def _(rid, params: dict) -> dict:
    return _asr(rid, lambda asr: asr.sign_in_poll(params["session_id"]))


@method("asr.signout")
@_profile_scoped
def _(rid, params: dict) -> dict:
    return _asr(rid, lambda asr: asr.sign_out())


@method("asr.transcribe")
@_profile_scoped
def _(rid, params: dict) -> dict:
    return _asr(rid, lambda asr: asr.transcribe(
        params["audio_base64"], params["content_type"], params.get("language"), params.get("duration_ms")))


def register(server) -> None:
    bind_module(globals(), server, skip=("_",))
    server._LONG_HANDLERS = server._LONG_HANDLERS | {"asr.signin.start", "asr.signin.poll", "asr.signout", "asr.transcribe"}

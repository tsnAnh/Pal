"""Speech-to-text through ChatGPT's Codex transcribe endpoint, for ``asr.*``.

The endpoint is unofficial and reverse-engineered (ported from https://github.com/Wangnov/codex-asr, MIT):
it can change or disappear without notice. It is reached with the ChatGPT sign-in Hermes already keeps for
the ``openai-codex`` provider (``hermes_cli.auth_codex``), so there is no second login and no second token
store. Tokens are handed to the HTTP call and nowhere else: never returned, logged or put in an error.
Audio lives in memory for one request.
"""

from __future__ import annotations

import base64
import binascii
import io
import logging
import secrets
import threading
import time
import wave
from dataclasses import dataclass
from typing import Any

import httpx

logger = logging.getLogger(__name__)

TRANSCRIBE_URL = "https://chatgpt.com/backend-api/transcribe"
ISSUER = "https://auth.openai.com"
MAX_AUDIO_BYTES = 25 * 1024 * 1024
MAX_AUDIO_SECONDS = 600
REQUEST_TIMEOUT = httpx.Timeout(60.0, connect=10.0)
MIN_POLL_INTERVAL_SECONDS = 3
SIGN_IN_LIFETIME_SECONDS = 15 * 60

SIGN_IN_REQUIRED = "asr_sign_in_required"
FAILED = "asr_failed"
AUDIO_TOO_LARGE = "asr_audio_too_large"
AUDIO_TOO_LONG = "asr_audio_too_long"
INVALID_AUDIO = "asr_invalid_audio"

_EXTENSION_BY_TYPE = {
    "audio/wav": "wav", "audio/x-wav": "wav", "audio/wave": "wav",
    "audio/webm": "webm", "audio/mpeg": "mp3", "audio/mp3": "mp3",
    "audio/mp4": "m4a", "audio/m4a": "m4a", "audio/x-m4a": "m4a", "audio/aac": "m4a",
    "audio/ogg": "ogg", "audio/flac": "flac", "audio/x-flac": "flac",
}
_WAV_TYPES = frozenset({"audio/wav", "audio/x-wav", "audio/wave"})


class AsrError(Exception):
    def __init__(self, code: str, message: str, *, retryable: bool = False) -> None:
        super().__init__(message)
        self.code, self.message, self.retryable = code, message, retryable


_SIGN_IN_NEEDED = AsrError(SIGN_IN_REQUIRED, "Sign in to ChatGPT to use speech-to-text.")


def _unavailable(message: str = "Speech-to-text isn't available right now. Try again in a moment.") -> AsrError:
    return AsrError(FAILED, message, retryable=True)


def _codex_auth():
    from hermes_cli import auth_codex
    return auth_codex


def status() -> dict[str, Any]:
    from hermes_cli.auth import get_codex_auth_status
    return {"signed_in": bool(get_codex_auth_status().get("logged_in")), "max_audio_bytes": MAX_AUDIO_BYTES, "max_audio_seconds": MAX_AUDIO_SECONDS}


def _credentials(*, force_refresh: bool = False) -> tuple[str, dict[str, str]]:
    """The access token and its account headers, refreshed once when ``force_refresh``. A pooled gateway key
    routed to another host is not a ChatGPT token and must never be sent to chatgpt.com."""
    from agent.codex_headers import codex_account_headers, is_official_codex_base_url
    from hermes_cli.auth_constants import AuthError
    try:
        creds = _codex_auth().resolve_codex_runtime_credentials(force_refresh=force_refresh)
    except AuthError as exc:
        if exc.relogin_required or exc.code in {"codex_auth_missing", "codex_auth_invalid_shape"}:
            raise _SIGN_IN_NEEDED from None
        raise _unavailable() from None
    token = str(creds.get("api_key") or "").strip()
    if not token or not is_official_codex_base_url(str(creds.get("base_url") or "")):
        raise _SIGN_IN_NEEDED
    return token, codex_account_headers(token)


def _decode(audio_base64: str, content_type: str, duration_ms: int | None) -> tuple[bytes, str, str]:
    media_type = content_type.split(";", 1)[0].strip().lower()
    extension = _EXTENSION_BY_TYPE.get(media_type)
    if extension is None:
        raise AsrError(INVALID_AUDIO, "That audio format isn't supported. Record again.")
    encoded = "".join(audio_base64.split())
    if len(encoded) > (MAX_AUDIO_BYTES // 3 + 1) * 4:
        raise AsrError(AUDIO_TOO_LARGE, "That recording is too large to transcribe. Record a shorter clip.")
    try:
        audio = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError):
        raise AsrError(INVALID_AUDIO, "The recording couldn't be read. Record again.") from None
    if not audio:
        raise AsrError(INVALID_AUDIO, "The recording is empty. Record again.")
    if len(audio) > MAX_AUDIO_BYTES:
        raise AsrError(AUDIO_TOO_LARGE, "That recording is too large to transcribe. Record a shorter clip.")
    seconds = _wav_seconds(audio) if media_type in _WAV_TYPES else None
    if seconds is None and duration_ms is not None:
        seconds = duration_ms / 1000
    if seconds is not None and seconds > MAX_AUDIO_SECONDS:
        raise AsrError(AUDIO_TOO_LONG, f"That recording is longer than {MAX_AUDIO_SECONDS // 60} minutes. Record a shorter clip.")
    return audio, media_type, extension


def _wav_seconds(audio: bytes) -> float | None:
    try:
        with wave.open(io.BytesIO(audio)) as reader:
            return reader.getnframes() / reader.getframerate()
    except (wave.Error, EOFError, ZeroDivisionError):
        return None


def _post(token: str, account: dict[str, str], audio: bytes, media_type: str, extension: str,
          language: str | None) -> httpx.Response:
    from hermes_cli.auth_constants import AuthError
    from hermes_cli.version_info import hermes_user_agent
    headers = {"Authorization": f"Bearer {token}", "originator": "hermes-agent",
               "User-Agent": hermes_user_agent("HermesAgent"), **account}
    try:
        with _codex_auth()._codex_http_client(timeout=REQUEST_TIMEOUT) as client:
            return client.post(TRANSCRIBE_URL, headers=headers, data={"language": language} if language else None,
                               files={"file": (f"audio.{extension}", audio, media_type)})
    except httpx.TimeoutException:
        raise _unavailable("Speech-to-text took too long. Try again.") from None
    except (httpx.HTTPError, AuthError) as exc:
        logger.warning("asr request failed (%s)", type(exc).__name__)
        raise _unavailable() from None


def transcribe(audio_base64: str, content_type: str, language: str | None = None,
               duration_ms: int | None = None) -> dict[str, Any]:
    audio, media_type, extension = _decode(audio_base64, content_type, duration_ms)
    token, account = _credentials()
    response = _post(token, account, audio, media_type, extension, language)
    if response.status_code in (401, 403):
        token, account = _credentials(force_refresh=True)
        response = _post(token, account, audio, media_type, extension, language)
        if response.status_code in (401, 403):
            raise _SIGN_IN_NEEDED
    return {"text": _text_of(response)}


def _text_of(response: httpx.Response) -> str:
    status = response.status_code
    if status == 413:
        raise AsrError(AUDIO_TOO_LARGE, "That recording is too large to transcribe. Record a shorter clip.")
    if status == 429 or status >= 500:
        raise _unavailable()
    if status != 200:
        logger.warning("asr upstream refused the request (http %s)", status)
        raise AsrError(FAILED, "Speech-to-text couldn't process that recording.")
    try:
        text = response.json().get("text")
    except (ValueError, AttributeError):
        text = None
    if not isinstance(text, str):
        raise AsrError(FAILED, "Speech-to-text didn't return any text. Try again.", retryable=True)
    return text.strip()


@dataclass(eq=False)
class _SignIn:
    session_id: str
    home: str
    device_auth_id: str
    user_code: str
    deadline: float
    interval: int
    next_poll: float


_lock = threading.RLock()
_flows: dict[str, _SignIn] = {}
_clock = time.monotonic


def _home() -> str:
    from hermes_constants import get_hermes_home
    return str(get_hermes_home())


def _sign_in_data(flow: _SignIn) -> dict[str, Any]:
    return {"session_id": flow.session_id, "user_code": flow.user_code,
            "verification_uri": f"{ISSUER}/codex/device",
            "expires_in": max(1, int(flow.deadline - _clock())), "interval": flow.interval}


def sign_in_start() -> dict[str, Any]:
    """Begin the ChatGPT device-code sign-in, or return the one still pending for this bot."""
    from hermes_cli.auth import CODEX_OAUTH_CLIENT_ID
    from hermes_cli.auth_constants import AuthError
    home = _home()
    with _lock:
        flow = _flows.get(home)
        if flow is not None and _clock() < flow.deadline:
            return _sign_in_data(flow)
        _flows.pop(home, None)
        try:
            response = _codex_auth()._codex_login_post(
                f"{ISSUER}/api/accounts/deviceauth/usercode", json={"client_id": CODEX_OAUTH_CLIENT_ID},
                headers={"Content-Type": "application/json"}, failure=("Couldn't reach ChatGPT", "asr_sign_in_unreachable"))
            body = response.json() if response.status_code == 200 else {}
            flow = _SignIn(
                secrets.token_urlsafe(12), home, str(body["device_auth_id"]), str(body["user_code"]),
                _clock() + SIGN_IN_LIFETIME_SECONDS, max(MIN_POLL_INTERVAL_SECONDS, int(body.get("interval", 5))),
                _clock() + MIN_POLL_INTERVAL_SECONDS)
        except (AuthError, KeyError, TypeError, ValueError):
            raise AsrError(FAILED, "Couldn't start the ChatGPT sign-in. Try again in a moment.", retryable=True) from None
        _flows[home] = flow
        return _sign_in_data(flow)


def _failed(message: str) -> dict[str, Any]:
    return {"state": "failed", "message": message}


def sign_in_poll(session_id: str) -> dict[str, Any]:
    """One check of the pending sign-in, at most once per interval. On ``signed_in`` the tokens are already
    saved by Hermes' own Codex login store and never leave this process."""
    from hermes_cli.auth import CODEX_OAUTH_CLIENT_ID
    from hermes_cli.auth_constants import AuthError
    home = _home()
    with _lock:
        flow = _flows.get(home)
        if flow is None or flow.session_id != session_id:
            return _failed("No ChatGPT sign-in is in progress.")
        now = _clock()
        if now >= flow.deadline:
            del _flows[home]
            return {"state": "expired", "message": "The sign-in code expired. Start again."}
        if now < flow.next_poll:
            return {"state": "pending"}
        flow.next_poll = now + flow.interval
        auth = _codex_auth()
        try:
            response = auth._codex_login_post(
                f"{ISSUER}/api/accounts/deviceauth/token",
                json={"device_auth_id": flow.device_auth_id, "user_code": flow.user_code},
                headers={"Content-Type": "application/json"}, failure=("Couldn't reach ChatGPT", "asr_sign_in_unreachable"))
        except AuthError:
            return {"state": "pending"}
        if response.status_code in (403, 404, 429):
            return {"state": "pending"}
        del _flows[home]
        if response.status_code != 200:
            return _failed("ChatGPT sign-in didn't complete. Try again.")
        try:
            tokens = auth._codex_exchange_authorization_code(ISSUER, CODEX_OAUTH_CLIENT_ID, response.json())
            auth._save_codex_tokens(
                {"access_token": tokens["access_token"], "refresh_token": tokens.get("refresh_token", "")})
        except (AuthError, OSError, KeyError, TypeError, ValueError) as exc:
            logger.warning("asr sign-in could not be completed (%s)", type(exc).__name__)
            return _failed("ChatGPT sign-in didn't complete. Try again.")
        return {"state": "signed_in"}


def sign_out() -> dict[str, Any]:
    from hermes_cli import model_provider_control
    with _lock:
        _flows.pop(_home(), None)
    model_provider_control.remove_credential("openai-codex")
    return {"signed_in": status()["signed_in"]}

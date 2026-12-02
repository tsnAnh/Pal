"""Speech-to-text through the gateway's ChatGPT sign-in (``methods_asr.py``, ``codex_asr.py``).

One sign-in per bot (profile), shared by every device of that bot. No result or error carries a token. The
transcribe endpoint behind it is unofficial and may change.
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from .base import Result
from .common import ProfileParams
from .registry import method


class AsrStatus(Result):
    signed_in: bool
    max_audio_bytes: int
    max_audio_seconds: int


class AsrSignInStartResult(Result):
    session_id: str
    user_code: str
    verification_uri: str
    expires_in: int
    interval: int


class AsrSignInPollParams(ProfileParams):
    session_id: str


class AsrSignInPollResult(Result):
    state: Literal["pending", "signed_in", "expired", "failed"]
    message: str | None = None


class AsrSignOutResult(Result):
    signed_in: bool


class AsrTranscribeParams(ProfileParams):
    """``content_type`` is one of audio/wav, webm, mpeg, mp4 (m4a), ogg, flac. ``duration_ms`` is the clip length the
    app measured; WAV length is read from the file itself."""

    audio_base64: str
    content_type: str = Field(max_length=100)
    language: str | None = Field(default=None, pattern=r"^[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8})*$", max_length=35)
    duration_ms: int | None = Field(default=None, ge=0)


class AsrTranscribeResult(Result):
    text: str


method("asr.status", params=ProfileParams, result=AsrStatus,
       doc="Whether this bot is signed in to ChatGPT for speech-to-text, and the clip limits.")
method("asr.signin.start", params=ProfileParams, result=AsrSignInStartResult,
       doc="Start the ChatGPT device-code sign-in (open verification_uri, enter user_code); a pending sign-in is "
           "returned again. Error 5330 data.code asr_failed when ChatGPT can't be reached.")
method("asr.signin.poll", params=AsrSignInPollParams, result=AsrSignInPollResult,
       doc="Check the sign-in, at most once per interval. signed_in: the login is saved for this bot and shared by "
           "its devices.")
method("asr.signout", params=ProfileParams, result=AsrSignOutResult,
       doc="Remove this bot's ChatGPT sign-in. signed_in stays true only if the bot still borrows another grant.")
method("asr.transcribe", params=AsrTranscribeParams, result=AsrTranscribeResult,
       doc="Transcribe one audio clip (base64) with the bot's ChatGPT sign-in. Error 5330 with data {code, retryable}: "
           "asr_sign_in_required (not signed in, or the sign-in no longer works after one refresh), asr_failed "
           "(upstream error or timeout; retryable says whether to try again), asr_audio_too_large, "
           "asr_audio_too_long, asr_invalid_audio. Never falls back to another engine; audio is not stored.")

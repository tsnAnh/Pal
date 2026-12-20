"""Transcribes a recorded file and filters Whisper hallucinations. No audio dependencies."""

import logging
import re
from typing import Any, Optional

logger = logging.getLogger(__name__)


# Whisper commonly hallucinates these phrases on silent/near-silent audio
# (matched with trailing '.'/'!' stripped, so the bare form suffices).
WHISPER_HALLUCINATIONS = {
    "thank you", "thanks for watching", "subscribe to my channel", "like and subscribe",
    "please subscribe", "thank you for watching", "bye", "you", "the end",
    # Non-English hallucinations (common on silence)
    "продолжение следует", "sous-titres", "sous-titres réalisés par la communauté d'amara.org",
    "sottotitoli creati dalla comunità amara.org", "untertitel von stephanie geiges",
    "amara.org", "www.mooji.org", "ご視聴ありがとうございました",
}

# Repetitive hallucinations (e.g. "Thank you. Thank you. Thank you.")
_HALLUCINATION_REPEAT_RE = re.compile(r'^(?:thank you|thanks|bye|you|ok|okay|the end|\.|\s|,|!)+$',
                                      flags=re.IGNORECASE)


def is_whisper_hallucination(transcript: str) -> bool:
    """Check if a transcript is a known Whisper hallucination on silence."""
    cleaned = transcript.strip().lower()
    return (not cleaned or cleaned.rstrip('.!') in WHISPER_HALLUCINATIONS
            or bool(_HALLUCINATION_REPEAT_RE.match(cleaned)))


def transcribe_recording(wav_path: str, model: Optional[str] = None) -> dict[str, Any]:
    """Transcribe a recorded file via ``transcribe_audio()``, filtering Whisper hallucinations;
    returns ``{success, transcript[, error]}``."""
    from speech.transcription.transcriber import transcribe_audio

    result = transcribe_audio(wav_path, model=model, source="voice_mode")
    if result.get("success") and is_whisper_hallucination(result.get("transcript", "")):
        logger.info("Filtered Whisper hallucination: %r", result["transcript"])
        return {"success": True, "transcript": "", "filtered": True}
    if result.get("no_speech"):
        return {"success": True, "transcript": "", "no_speech": True}
    return result

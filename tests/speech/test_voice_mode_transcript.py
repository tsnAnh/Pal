"""speech.voice_mode_transcript: recorded-file transcription and the Whisper hallucination filter."""

from unittest.mock import MagicMock, patch

from speech.voice_mode_transcript import is_whisper_hallucination, transcribe_recording


class TestTranscribeRecording:
    def test_filters_whisper_hallucination(self):
        mock_transcribe = MagicMock(return_value={"success": True, "transcript": "Thank you."})
        with patch("speech.transcription.transcriber.transcribe_audio", mock_transcribe):
            result = transcribe_recording("/tmp/test.wav")

        assert result == {"success": True, "transcript": "", "filtered": True}

    def test_real_speech_is_returned(self):
        mock_transcribe = MagicMock(return_value={"success": True, "transcript": "Bye for now, see you later"})
        with patch("speech.transcription.transcriber.transcribe_audio", mock_transcribe):
            result = transcribe_recording("/tmp/test.wav", model="base")

        assert result["transcript"] == "Bye for now, see you later"
        assert not result.get("filtered")
        mock_transcribe.assert_called_once_with("/tmp/test.wav", model="base", source="voice_mode")

    def test_no_speech_returns_an_empty_transcript(self):
        mock_transcribe = MagicMock(return_value={"success": False, "transcript": "", "no_speech": True})
        with patch("speech.transcription.transcriber.transcribe_audio", mock_transcribe):
            result = transcribe_recording("/tmp/test.wav")

        assert result == {"success": True, "transcript": "", "no_speech": True}

    def test_provider_error_is_returned_as_is(self):
        mock_transcribe = MagicMock(return_value={
            "success": False,
            "transcript": "",
            "error": "STT is disabled in config.yaml",
        })
        with patch("speech.transcription.transcriber.transcribe_audio", mock_transcribe):
            result = transcribe_recording("/tmp/test.wav", model="base")

        assert result["success"] is False
        assert "STT is disabled" in result["error"]
        mock_transcribe.assert_called_once()


class TestWhisperHallucinationFilter:
    def test_known_hallucinations(self):
        assert is_whisper_hallucination("Thank you.") is True
        assert is_whisper_hallucination("thank you") is True
        assert is_whisper_hallucination("Thanks for watching.") is True
        assert is_whisper_hallucination("Bye.") is True
        assert is_whisper_hallucination("  Thank you.  ") is True
        assert is_whisper_hallucination("you") is True
        assert is_whisper_hallucination("Thank you. Thank you. Thank you.") is True

    def test_real_speech_not_filtered(self):
        assert is_whisper_hallucination("Hello, how are you?") is False
        assert is_whisper_hallucination("Thank you for your help with the project.") is False
        assert is_whisper_hallucination("Can you explain this code?") is False
        assert is_whisper_hallucination("Stop.") is False

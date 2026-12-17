"""TTS output-path errors preserve the file-safety denial class."""

import json
from pathlib import Path

from tools.tts_tool import text_to_speech_tool


def _assert_safe_root_error(result: str, safe_root: Path) -> None:
    data = json.loads(result)
    assert data["success"] is False
    assert "outside HERMES_WRITE_SAFE_ROOT" in data["error"]
    assert str(safe_root) in data["error"]
    assert "credential" not in data["error"]


def test_tts_reports_safe_root_denial(tmp_path, monkeypatch):
    safe_root = tmp_path / "allowed"
    safe_root.mkdir()
    monkeypatch.setenv("HERMES_WRITE_SAFE_ROOT", str(safe_root))

    result = text_to_speech_tool("hello", output_path=str(tmp_path / "outside.mp3"))

    _assert_safe_root_error(result, safe_root)


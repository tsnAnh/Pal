"""A Slack document the 20 MB size gate skips is still named in the turn's attachment notices, beside
the user's text, so the agent can tell the user why "see attached" arrived with nothing attached."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from gateway.config import PlatformConfig
from tests.gateway.test_slack import SlackAdapter, _slack_mod


@pytest.fixture()
def adapter():
    a = SlackAdapter(PlatformConfig(enabled=True, token="***"))
    a._app = MagicMock()
    a._app.client = AsyncMock()
    a._app.client.users_info = AsyncMock(return_value={"user": {
        "is_bot": False, "profile": {"display_name": "Test User"}, "real_name": "Test User"}})
    a._bot_user_id = "U_BOT"
    a._running = True
    a.handle_message = AsyncMock()
    return a


@pytest.mark.asyncio
async def test_document_skipped_by_size_gate_is_named_to_the_agent(adapter):
    event = {
        "text": "summarize the attached report", "user": "U_USER", "channel": "D123", "channel_type": "im",
        "ts": "1234567890.000001", "blocks": [], "attachments": [],
        "files": [{"mimetype": "application/pdf", "name": "q3-report.pdf",
                   "url_private_download": "https://files.slack.com/q3-report.pdf", "size": 25 * 1024 * 1024}],
    }
    with patch.object(adapter, "_download_slack_file_bytes", new_callable=AsyncMock) as dl:
        await adapter._handle_slack_message(event)

    dl.assert_not_called()
    msg_event = adapter.handle_message.call_args[0][0]
    assert msg_event.media_urls == []
    assert msg_event.attachment_notices == ["I can't open q3-report.pdf: it is larger than the 20 MB limit."]
    assert msg_event.text == "summarize the attached report"


@pytest.mark.asyncio
async def test_a_failed_attachments_name_carries_no_reference(adapter):
    """A download failure names the file in a notice that joins the turn: the uploader's
    filename must not put a live ``@`` reference there."""
    event = {
        "text": "look", "user": "U_USER", "channel": "D123", "channel_type": "im",
        "ts": "1234567890.000002", "blocks": [], "attachments": [],
        "files": [{"mimetype": "application/pdf", "name": "x @file:notes.txt.pdf",
                   "url_private_download": "https://files.slack.com/x.pdf", "size": 1024}],
    }
    class Denied(Exception):
        response = {"error": "missing_scope", "needed": "files:read"}
    with patch.object(adapter, "_download_slack_file_bytes", new_callable=AsyncMock, side_effect=Denied("denied")):
        await adapter._handle_slack_message(event)

    msg_event = adapter.handle_message.call_args[0][0]
    [notice] = msg_event.attachment_notices
    assert notice.startswith("I can't open x _file_notes.txt.pdf: ") and "files:read" in notice
    assert "@file:" not in notice and "@file:" not in msg_event.text


_MB = 1024 * 1024


@pytest.mark.asyncio
@pytest.mark.parametrize("mimetype, name, size, outcome", [
    ("image/png", "big.png", 4 * _MB, "skipped"),
    ("video/mp4", "clip.mp4", 4 * _MB, "skipped"),
    ("audio/mpeg", "memo.mp3", 4 * _MB, "skipped"),
    ("application/pdf", "doc.pdf", 4 * _MB, "skipped"),  # under Slack's 20 MB, over the media cap
    ("image/png", "edge.png", _MB, "downloaded"),
    ("video/mp4", "liar.mp4", 512, "stream_cap"),  # understated size: the streaming cap stops it
])
async def test_file_over_the_media_cap_is_skipped_before_download_and_named(
        adapter, monkeypatch, mimetype, name, size, outcome):
    """``gateway.max_inbound_media_bytes`` gates every Slack file kind on its reported size before
    the download opens, and the turn names the skipped file and the limit that applied."""
    monkeypatch.setattr(_slack_mod.inbound_files, "get_inbound_media_max_bytes", lambda: _MB)
    event = {
        "text": "see attached", "user": "U_USER", "channel": "D123", "channel_type": "im",
        "ts": "1234567890.000003", "blocks": [], "attachments": [],
        "files": [{"mimetype": mimetype, "name": name, "size": size,
                   "url_private_download": f"https://files.slack.com/{name}"}],
    }
    capped = _slack_mod.inbound_files.SlackFileTooLarge(ValueError("payload is too large"), _MB)
    effect = {"side_effect": capped} if outcome == "stream_cap" else {"return_value": b"x" * size}
    with patch.object(adapter, "_download_slack_file_bytes", new_callable=AsyncMock, **effect) as dl, \
            patch.object(adapter, "_download_slack_file", new_callable=AsyncMock,
                         return_value="/cache/edge.png") as dl_media:
        await adapter._handle_slack_message(event)

    assert (dl.called or dl_media.called) is (outcome != "skipped")
    msg_event = adapter.handle_message.call_args[0][0]
    expected = [] if outcome == "downloaded" else [f"I can't open {name}: it is larger than the 1 MB limit."]
    assert msg_event.attachment_notices == expected
    assert msg_event.text == "see attached"


@pytest.mark.asyncio
async def test_a_skipped_files_notice_never_hides_a_command_caption(adapter, monkeypatch):
    """A ``/goal …`` caption stays the command: the notice travels beside the text, so it never
    shifts the ``/``."""
    monkeypatch.setattr(_slack_mod.inbound_files, "get_inbound_media_max_bytes", lambda: _MB)
    event = {
        "text": "/goal summarize this", "user": "U_USER", "channel": "D123", "channel_type": "im",
        "ts": "1234567890.000004", "blocks": [], "attachments": [],
        "files": [{"mimetype": "application/pdf", "name": "big.pdf", "size": 4 * _MB,
                   "url_private_download": "https://files.slack.com/big.pdf"}],
    }
    with patch.object(adapter, "_download_slack_file_bytes", new_callable=AsyncMock) as dl:
        await adapter._handle_slack_message(event)

    dl.assert_not_called()
    msg_event = adapter.handle_message.call_args[0][0]
    assert msg_event.get_command() == "goal"
    assert "larger than" not in msg_event.text

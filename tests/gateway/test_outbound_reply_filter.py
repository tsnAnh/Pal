import pytest

from agent.i18n import t
from gateway.config import Platform, PlatformConfig
from gateway.outbound.send import _send_to_platform
from gateway.platforms.base import BasePlatformAdapter, SendResult
from session_rules.turns import STEER_MARKER_CLOSE, STEER_MARKER_OPEN


class CaptureAdapter(BasePlatformAdapter):
    def __init__(self, platform):
        super().__init__(PlatformConfig(enabled=True, token="***"), platform)
        self.sent = []

    async def connect(self, *, is_reconnect: bool = False) -> bool:
        return True

    async def disconnect(self) -> None:
        return None

    async def get_chat_info(self, chat_id):
        return {"name": chat_id, "type": "dm"}

    async def send(self, chat_id, content, reply_to=None, metadata=None) -> SendResult:
        self.sent.append(content)
        return SendResult(success=True, message_id="m1")


@pytest.fixture(autouse=True)
def isolated_home(monkeypatch, tmp_path):
    import gateway.run as gateway_run

    for name in ("HERMES_GATEWAY_BUSY_ACK_ENABLED", "HERMES_GATEWAY_BUSY_STEER_ACK_ENABLED"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    monkeypatch.setattr(gateway_run, "_hermes_home", tmp_path)


async def _delivered(platform, text):
    adapter = CaptureAdapter(platform)
    await adapter.send("C1", text)
    return adapter.sent


@pytest.mark.asyncio
@pytest.mark.parametrize("platform", [Platform.SLACK, Platform.DISCORD, Platform.TELEGRAM, Platform.LOCAL])
async def test_a_replayed_steer_wrapper_reaches_no_platform(platform):
    reply = f"Done.\n\n{STEER_MARKER_OPEN}\nuse the blue one\n{STEER_MARKER_CLOSE}"
    assert await _delivered(platform, reply) == ["Done.\n\nuse the blue one"]


@pytest.mark.asyncio
@pytest.mark.parametrize("platform", [Platform.SLACK, Platform.DISCORD])
@pytest.mark.parametrize("head", ["interrupting_head", "queued_head", "steered_head", "redirected_head"])
async def test_busy_notices_never_reach_a_slack_or_discord_bot(platform, head):
    notice = t("gateway.busy.ack", head=t(f"gateway.busy.{head}"), detail=" (2 min elapsed)", tail=".")
    assert await _delivered(platform, notice) == []


@pytest.mark.asyncio
async def test_a_busy_notice_the_owner_switched_on_still_arrives(monkeypatch):
    monkeypatch.setenv("HERMES_GATEWAY_BUSY_ACK_ENABLED", "true")
    notice = t("gateway.busy.ack", head=t("gateway.busy.queued_head"), detail="", tail=".")
    assert await _delivered(Platform.SLACK, notice) == [notice]


@pytest.mark.asyncio
@pytest.mark.parametrize("platform, kept", [(Platform.SLACK, False), (Platform.LOCAL, True)])
async def test_the_new_session_tip_stays_off_external_chats(platform, kept):
    reply = "Started a new session." + t("gateway.reset.tip", tip="Use /model to switch models")
    (sent,) = await _delivered(platform, reply)
    assert ("Tip" in sent) is kept
    assert sent.startswith("Started a new session.")


@pytest.mark.asyncio
async def test_standalone_deliveries_use_the_same_filter(monkeypatch):
    seen = []

    async def sender(pconfig, chat_id, message, **kwargs):
        seen.append(message)
        return {"success": True}

    monkeypatch.setattr("gateway.outbound.send._plugin_standalone_sender", lambda name: (sender, None))
    reply = f"Routine finished.\n{STEER_MARKER_OPEN}\nskip tests\n{STEER_MARKER_CLOSE}"
    await _send_to_platform(Platform.TELEGRAM, PlatformConfig(enabled=True, token="***"), "C1", reply)
    assert seen == ["Routine finished.\nskip tests"]
    notice = t("gateway.busy.ack", head=t("gateway.busy.interrupting_head"), detail="", tail=".")
    seen.clear()
    await _send_to_platform(Platform.TELEGRAM, PlatformConfig(enabled=True, token="***"), "C1", notice)
    assert seen == []


class KeywordOnlyAdapter(CaptureAdapter):
    async def send(self, *, chat_id, content, reply_to=None, metadata=None) -> SendResult:
        self.sent.append(content)
        return SendResult(success=True, message_id="m1")


@pytest.mark.asyncio
async def test_filtering_keeps_the_way_the_adapter_was_called():
    adapter = KeywordOnlyAdapter(Platform.SLACK)
    reply = f"Done.\n{STEER_MARKER_OPEN}\nuse the blue one\n{STEER_MARKER_CLOSE}"
    await adapter.send(chat_id="C1", content=reply)
    assert adapter.sent == ["Done.\nuse the blue one"]


@pytest.mark.asyncio
async def test_an_adapter_that_never_set_its_platform_still_sends():
    adapter = CaptureAdapter.__new__(CaptureAdapter)
    adapter.sent = []
    await adapter.send("C1", "hello")
    assert adapter.sent == ["hello"]

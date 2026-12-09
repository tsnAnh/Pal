"""The real Slack gateway keeps support replies and their question receipts short."""

from __future__ import annotations

import json

import pytest

from tests.e2e.core.platforms import _contract as C
from tests.e2e.core.platforms import _member_rig as M
from tests.fakes.fake_llm_provider import Text, ToolCall
from tests.fakes.platforms._standin import wait_until

pytestmark = [pytest.mark.spawns_gateway_lookalike, pytest.mark.platforms("posix")]

QUESTION = "App báo lỗi gì khi chị đăng nhập?"
LONG_ASK = (
    "Vậy chị đã tải được app rồi và giờ chỉ kẹt ở màn hình đăng nhập. "
    "Em không xem được log hay tài khoản từ khung chat này.\n\n"
    "Chị cho em thông tin để chuyển cho chủ em:\n"
    f"- {QUESTION} Chị chụp màn hình gửi vào đây giúp em.\n"
    "- Chị đang đăng nhập bằng email nào, và bằng cách nào?"
)
SHORT_RESULT = "Em chưa xác nhận được tài khoản đã được tạo."
LONG_RESULT = (
    f"{SHORT_RESULT} Lỗi này chưa cho biết nguyên nhân.\n\n"
    "Có hai khả năng và nhiều chỗ khác nhau cần kiểm tra. "
    "Chị thử đăng ký, đặt lại mật khẩu rồi nhắn cho em để em chuyển tiếp."
)


@pytest.fixture(scope="module", params=[False, True], ids=["ordinary-profile", "bot-mode-profile"])
def world(request, tmp_path_factory):
    def prepare(gw, _drv):
        if request.param:
            (gw.hermes_home / "profile.yaml").write_text(
                "ui_meta:\n  hermes-bots:\n    shape: cloud\n", encoding="utf-8")

    display = {"streaming": True, "interim_assistant_messages": True, "tool_progress": "all", "thinking_progress": True}
    built = M.make_world(tmp_path_factory, "concise-slack", audience={"policy": "workspace"}, extra_cfg={
        "streaming": {"enabled": True},
        "platforms": {"slack": {"extra": {"native_task_cards": True}}},
        "display": {"platforms": {"slack": display}},
    }, prepare=prepare)
    yield built
    M.teardown(built)


def outgoing(world, channel):
    return [C.norm(v.text) for v in world.drv.visible(channel)]


@pytest.mark.parametrize("explicit", [False, True], ids=["plain-question-card", "clarify-tool-card"])
def test_support_question_keeps_its_meaning_without_context_or_answer_echo(world, explicit):
    channel, token = ("C0000TOOL", "concise-tool") if explicit else ("C0000SUP", "concise-support")
    ask = ToolCall("clarify", {"questions": [{"question": LONG_ASK}]}, text=LONG_ASK) if explicit else Text(LONG_ASK)
    M.scripted(world, token, ask, Text(LONG_RESULT))
    thread = M.post(world, M.ALICE, channel, f"Em mở app rồi mà không đăng nhập được [in:{token}]")
    wait_until(lambda: world.drv.standin.buttons(channel), "answerable Slack question",
               timeout=C.TURN_TIMEOUT, on_timeout=world.ctx)
    asked = outgoing(world, channel)

    answer = f"Báo invalid password, mã tham chiếu fixture-unique-981. [in:{token}]"
    M.post(world, M.ALICE, channel, answer, mention=False, thread_ts=thread)
    wait_until(lambda: any(SHORT_RESULT in text for text in outgoing(world, channel)), "one follow-up reply",
               timeout=C.TURN_TIMEOUT, on_timeout=world.ctx)
    world.gw.wait_idle()
    assert asked == [f"❓ {QUESTION}"]
    assert not world.drv.standin.buttons(channel)
    public = outgoing(world, channel)
    assert len(public) == 2
    assert SHORT_RESULT in public[-1] and "Chị thử" not in public[-1]
    assert any(answer in str(m.get("content")) for m in world.request(token, -1)["messages"])
    assert "fixture-unique-981" not in json.dumps([
        c.params for c in world.drv.standin.calls_of("chat.update") if c.params.get("channel") == channel])


def test_owner_slack_dm_does_not_stream_an_overlong_draft(world):
    channel, token = f"D{M.OWNER[1:]}", "concise-owner"
    M.scripted(world, token, Text(LONG_RESULT))
    M.dm(world, M.OWNER, f"Cho anh biết em đã xác nhận được gì [in:{token}]")
    wait_until(lambda: outgoing(world, channel), "final owner reply", timeout=C.TURN_TIMEOUT, on_timeout=world.ctx)
    world.gw.wait_idle()
    assert outgoing(world, channel) == [f"{SHORT_RESULT} Lỗi này chưa cho biết nguyên nhân."]
    assert not [c for c in world.drv.standin.calls_of("chat.startStream") if c.params.get("channel") == channel]

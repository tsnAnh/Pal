import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from plugins.platforms.discord.adapter import ClarifyChoiceView, DiscordAdapter
from gateway.config import PlatformConfig
from tests.gateway.test_discord_clarify_buttons import _clear_clarify_state
from approval import clarify_gateway as cm

OWNER, MEMBER, STRANGER = "42", "43", "99"
OWNER_ONLY = {"requester_id": OWNER, "requester_name": "olive", "chat_type": "group", "approvers": []}


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    for name in ("DISCORD_ALLOW_ALL_USERS", "GATEWAY_ALLOW_ALL_USERS", "GATEWAY_ALLOWED_USERS"):
        monkeypatch.delenv(name, raising=False)
    _clear_clarify_state()
    yield
    _clear_clarify_state()


def _embed():
    embed = SimpleNamespace(color=None, footer_text=None)
    embed.set_footer = lambda *, text: setattr(embed, "footer_text", text)
    return embed


async def _ask(choices, clarify_id="cid", authority=None, question="Which one?"):
    adapter = DiscordAdapter(PlatformConfig(enabled=True, token="t", extra={}))
    adapter._client = MagicMock()
    adapter._allowed_user_ids, adapter._allowed_role_ids = {OWNER, MEMBER}, set()
    message = SimpleNamespace(id=7, embeds=[_embed()], edit=AsyncMock())
    channel = SimpleNamespace(send=AsyncMock(return_value=message))
    adapter._resolve_channel = AsyncMock(return_value=channel)
    cm.register(clarify_id, "sk", question, choices, authority={} if authority is None else authority)
    result = await adapter.send_clarify(
        chat_id="9001", question=question, choices=choices, clarify_id=clarify_id, session_key="sk")
    assert result.success
    return adapter, channel.send.call_args.kwargs["view"], message


def _interaction(user_id, message=None):
    response = SimpleNamespace(
        send_message=AsyncMock(), send_modal=AsyncMock(), edit_message=AsyncMock(), defer=AsyncMock())
    return SimpleNamespace(user=SimpleNamespace(id=user_id, display_name=f"user{user_id}", roles=[]),
                           response=response, message=message, channel_id=1, guild=None)


async def _open_modal(view, user_id, message):
    interaction = _interaction(user_id, message)
    await view._on_other(interaction)
    return interaction.response.send_modal.await_args.args[0]


async def _submit(modal, user_id, text, message):
    modal.answer.value = text
    interaction = _interaction(user_id, message)
    await modal.on_submit(interaction)
    return interaction


@pytest.mark.asyncio
async def test_open_ended_question_carries_the_other_and_skip_buttons():
    adapter, view, _message = await _ask(None)

    assert isinstance(view, ClarifyChoiceView) and adapter.renders_clarify_buttons is True
    assert [child.custom_id for child in view.children] == ["clarify:cid:other", "clarify:cid:skip"]
    assert cm.get_pending_for_session("sk").clarify_id == "cid"


@pytest.mark.asyncio
async def test_other_opens_a_modal_whose_submit_answers_and_stamps_the_card():
    _adapter, view, message = await _ask(["a", "b"])
    modal = await _open_modal(view, MEMBER, message)

    assert not view.resolved and cm._entries["cid"].awaiting_text is False
    assert not any(getattr(child, "disabled", False) for child in view.children)
    submitted = await _submit(modal, MEMBER, "  my own answer ", message)

    assert cm._entries["cid"].response == "my own answer"
    edited = submitted.response.edit_message.await_args.kwargs
    assert "user43" in edited["embed"].footer_text and "my own answer" in edited["embed"].footer_text
    assert all(child.disabled for child in view.children) and view.is_finished()


@pytest.mark.asyncio
async def test_a_second_submit_or_a_later_click_answers_once():
    _adapter, view, message = await _ask(["a", "b"])
    modal = await _open_modal(view, MEMBER, message)

    await _submit(modal, MEMBER, "first", message)
    again = await _submit(modal, MEMBER, "second", message)
    clicked = _interaction(MEMBER, message)
    await view._resolve_choice(clicked, 0, "a")

    assert cm._entries["cid"].response == "first"
    for interaction in (again, clicked):
        assert interaction.response.send_message.await_args.kwargs["ephemeral"] is True
        interaction.response.edit_message.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("intruder", [STRANGER, MEMBER])
async def test_a_refused_submit_is_ephemeral_and_leaves_the_clarify_pending(intruder):
    _adapter, view, message = await _ask(["a"], authority=OWNER_ONLY)
    modal = await _open_modal(view, OWNER, message)

    refused = await _submit(modal, intruder, "hijack", message)

    assert refused.response.send_message.await_args.kwargs["ephemeral"] is True
    refused.response.edit_message.assert_not_awaited()
    assert not cm._entries["cid"].event.is_set() and not view.resolved


@pytest.mark.asyncio
async def test_blank_and_skip_submissions():
    _adapter, view, message = await _ask(None)
    modal = await _open_modal(view, MEMBER, message)

    blank = await _submit(modal, MEMBER, "   ", message)
    assert blank.response.send_message.await_args.kwargs["ephemeral"] is True
    assert not cm._entries["cid"].event.is_set() and not view.resolved

    await _submit(modal, MEMBER, "skip", message)
    assert cm._entries["cid"].response == cm.SKIPPED


@pytest.mark.asyncio
async def test_submit_after_the_clarify_ended_stamps_expired():
    _adapter, view, message = await _ask(None)
    modal = await _open_modal(view, MEMBER, message)
    cm.clear_session("sk")

    late = await _submit(modal, MEMBER, "late", message)

    footer = late.response.edit_message.await_args.kwargs["embed"].footer_text
    assert "expired" in footer.lower() and "late" not in footer


@pytest.mark.asyncio
async def test_failed_modal_falls_back_to_a_typed_answer_that_can_still_be_retired():
    adapter, view, message = await _ask(["a", "b"])
    interaction = _interaction(MEMBER, message)
    interaction.response.send_modal.side_effect = RuntimeError("interaction expired")

    await view._on_other(interaction)

    assert cm.get_pending_for_session("sk").awaiting_text is True
    assert "Awaiting typed response" in interaction.response.edit_message.await_args.kwargs["embed"].footer_text
    await adapter.retire_clarify_card("cid", "answered: typed")
    assert message.embeds[0].footer_text == "answered: typed"


@pytest.mark.asyncio
async def test_retire_disables_the_card_once():
    adapter, view, message = await _ask(["a", "b"])

    await adapter.retire_clarify_card("cid", "expired notice")
    await adapter.retire_clarify_card("cid", "second notice")
    await adapter.retire_clarify_card("unknown", "ghost")

    message.edit.assert_awaited_once()
    assert message.embeds[0].footer_text == "expired notice"
    assert all(child.disabled for child in view.children) and view.resolved and view.is_finished()


@pytest.mark.asyncio
async def test_retire_leaves_an_answered_card_alone():
    adapter, view, message = await _ask(["a", "b"])
    await view._resolve_choice(_interaction(MEMBER, message), 0, "a")

    await adapter.retire_clarify_card("cid", "late notice")

    message.edit.assert_not_awaited()


@pytest.mark.asyncio
async def test_retirable_cards_are_bounded():
    adapter, _view, _message = await _ask(["a"])
    adapter._CLARIFY_VIEW_MAX = 2
    for n in range(4):
        await adapter.send_clarify(
            chat_id="9001", question="q", choices=["a"], clarify_id=f"c{n}", session_key="sk")

    assert list(adapter._clarify_views) == ["c2", "c3"]


@pytest.mark.asyncio
@pytest.mark.parametrize("configured,expected", [(None, None), (0, None), (45, 45), (7200, 7200)])
async def test_view_and_modal_wait_as_long_as_the_clarify(tmp_path, configured, expected):
    from hermes_constants import reset_hermes_home_override, set_hermes_home_override

    lines = "approvals:\n  discord_prompt_timeout: 600\n"
    if configured is not None:
        lines += f"agent:\n  clarify_timeout: {configured}\n"
    (tmp_path / "config.yaml").write_text(lines, encoding="utf-8")
    token = set_hermes_home_override(str(tmp_path))
    try:
        view = ClarifyChoiceView(["yes"], "cid", set())
        assert view.timeout == expected
        assert view.build_modal(MEMBER).timeout == expected
    finally:
        reset_hermes_home_override(token)


def _button(view, suffix):
    return next(child for child in view.children if child.custom_id.endswith(f":{suffix}"))


@pytest.mark.asyncio
@pytest.mark.parametrize("count", [0, 2, 23, 30])
async def test_every_view_ends_with_other_and_skip_within_discord_limit(count):
    choices = ["a (Recommended)", *(f"c{n}" for n in range(1, count))][:count]
    adapter, view, _message = await _ask(choices or None)

    ids = [child.custom_id for child in view.children]
    assert ids[-2:] == ["clarify:cid:other", "clarify:cid:skip"] and len(ids) == min(count, 23) + 2
    assert not count or view.children[0].label == "1. a (Recommended)"
    assert adapter.renders_clarify_skip is True


@pytest.mark.asyncio
async def test_skip_resolves_once_and_disables_the_card():
    _adapter, view, message = await _ask(["a", "b"])
    first, second = _interaction(MEMBER, message), _interaction(OWNER, message)

    await asyncio.gather(_button(view, "skip").callback(first), _button(view, "skip").callback(second))

    assert cm._entries["cid"].response == cm.SKIPPED
    footer = first.response.edit_message.await_args.kwargs["embed"].footer_text
    assert "user43 skipped" in footer
    assert all(child.disabled for child in view.children) and view.is_finished()
    assert second.response.send_message.await_args.kwargs["ephemeral"] is True
    second.response.edit_message.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("intruder", [STRANGER, MEMBER])
async def test_a_refused_skip_matches_the_other_buttons(intruder):
    _adapter, view, message = await _ask(["a"], authority=OWNER_ONLY)
    chosen, skipped = _interaction(intruder, message), _interaction(intruder, message)

    await view._resolve_choice(chosen, 0, "a")
    await _button(view, "skip").callback(skipped)

    assert skipped.response.send_message.await_args == chosen.response.send_message.await_args
    skipped.response.edit_message.assert_not_awaited()
    assert not cm._entries["cid"].event.is_set() and not view.resolved


@pytest.mark.asyncio
async def test_skip_after_the_clarify_ended_stamps_expired():
    _adapter, view, message = await _ask(None)
    cm.clear_session("sk")
    late = _interaction(MEMBER, message)

    await _button(view, "skip").callback(late)

    assert "expired" in late.response.edit_message.await_args.kwargs["embed"].footer_text.lower()

"""A scripted prelude's tool call id is unique per chat: a bot's opening plays the same card at the
same place in every new chat, and the desktop keys tool rows by that id."""

from agent.turn_scripted_prelude import prelude_call_id


def test_the_same_card_at_the_same_place_gets_a_different_id_in_another_chat():
    args = {"questions": [{"question": "What do you want me for?"}]}
    first = prelude_call_id("chat-1", "clarify", args, 1)

    assert first == prelude_call_id("chat-1", "clarify", args, 1)
    assert first != prelude_call_id("chat-2", "clarify", args, 1)

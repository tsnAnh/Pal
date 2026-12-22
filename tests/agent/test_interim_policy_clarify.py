"""Text beside a ``clarify`` call is what the person is asked to decide on, so no interim policy withholds it."""

from agent.interim_delivery import InterimDelivery, InterimPolicy, stage_narration
from run_agent import AIAgent

CONTEXT = "Option A keeps the data, option B drops it."


def _agent(owner_turn):
    agent = AIAgent.__new__(AIAgent)
    agent.interim_delivery = InterimDelivery(InterimPolicy.FIRST, owner_turn)
    agent._interim_opening_open = False
    shown = []
    agent.interim_assistant_callback = lambda text, *, already_streamed=False: shown.append(text)
    return agent, shown


def _row(tool):
    return {"role": "assistant", "content": CONTEXT,
            "tool_calls": [{"id": "c1", "type": "function", "function": {"name": tool, "arguments": "{}"}}]}


def test_clarify_context_is_shown_even_after_the_opening_and_on_a_machine_turn():
    agent, shown = _agent(owner_turn=False)
    row = _row("clarify")

    stage_narration(agent, row)
    agent._emit_interim_assistant_message(row)

    assert shown == [CONTEXT]
    assert "display_kind" not in row


def test_other_tool_text_after_the_opening_is_neither_shown_nor_kept_for_history():
    agent, shown = _agent(owner_turn=True)
    row = _row("terminal")

    stage_narration(agent, row)
    agent._emit_interim_assistant_message(row)

    assert shown == []
    assert row["display_kind"] == "hidden"

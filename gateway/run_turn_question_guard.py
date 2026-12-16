from __future__ import annotations

from collections.abc import Callable
from functools import partial

from agent.memory_context import fence_recalled_context
from gateway.config import Platform
from gateway.display_config import resolve_display_setting, uses_compact_slack_replies
from gateway.outbound.concise import concise_question
from gateway.plain_question import parse_plain_question
from gateway.run_turn_progress import local_viewer_turn
from gateway.run_turn_runner import _finite_viewer_turn
from gateway.run_turn_runner_clarify_delivery import clarify_context_sink, draws_buttons
from tools import owner_decisions
from tools.clarify_split import split_question
from tools.clarify_tool import display_choices, display_copies, strip_recommended
from approval.human_input_hooks import human_input_request

_CARD = "[Your question was shown to the user as a clarify card. "
_ANSWERED = _CARD + "Their answer: {answer}]"
_UNANSWERED = _CARD + "{ending}, so there is no answer.]"
_ENDINGS = {"submitted": "They skipped it", "timed_out": "It timed out", "cancelled": "It was cancelled"}
_DECIDED = ("[Your question was not shown: your owner already decided it. Act on this decision: {text} ({date}). "
            "Only when your owner is changing their mind, ask it with the clarify tool and confirm_change=true.]")


def question_guard_for(turn) -> Callable[[str, bool], str | None] | None:
    return partial(_ask_as_card, turn) if _someone_can_answer(turn) else None


def _someone_can_answer(turn) -> bool:
    from gateway.run import _platform_config_key

    ctx = turn._ctx
    source = ctx.source
    if (ctx.persist_user_display_kind is not None or ctx.scheduled_heartbeat or ctx.mute_notification_reply
            or ctx.inbound_message_id is None or source.platform == Platform.LOCAL):
        return False
    if local_viewer_turn(turn) or _finite_viewer_turn() or source.is_bot is True or not source.user_id:
        return False
    return resolve_display_setting(ctx.user_config, _platform_config_key(source.platform), "clarify_guard", True)


def _ask_as_card(turn, text: str, already_streamed: bool) -> str | None:
    question = parse_plain_question(fence_recalled_context(text))
    if question is None:
        return None
    ctx = turn._ctx
    concise = not question.options and uses_compact_slack_replies(ctx.source.platform, ctx.user_config)
    head = concise_question(question.head) if concise else split_question(question.head, question.options)[1]
    if not head:
        return None
    asked = {"qid": "q0", "question": head,
             "choices_offered": list(question.options) or None, "send": None}
    if settled := owner_decisions.answers_for([asked]):
        decision = settled["q0"]["decision"]
        return _DECIDED.format(text=decision["text"], date=decision["decided_on"])
    if not draws_buttons(turn._ctx._status_adapter):
        return None
    if concise:
        head = display_copies([head])[0]
    else:
        details, head = split_question(display_copies([question.head])[0], question.options)
        _show_explanation(turn, question.context, details, already_streamed)
    options = display_copies(list(question.options))
    card = {"qid": "q0", "question": head, "choices": display_choices(options, question.recommended),
            "multi_select": False, "options_read": True}
    with human_input_request("clarify", prompt=head) as human:
        reply = turn._clarify_callback_sync([card])
        human.outcome = reply["outcome"]
    if reply["outcome"] == "undelivered":
        return None
    answer = reply["answers"].get("q0")
    if not answer:
        return _UNANSWERED.format(ending=_ENDINGS[reply["outcome"]])
    picked = strip_recommended(answer)
    chosen = dict(zip(options, question.options)).get(picked, picked)
    owner_decisions.record_clarify([asked], [{"status": "answered", "user_response": chosen}], reply)
    return _ANSWERED.format(answer=chosen)


def _show_explanation(turn, context: str, details: str, already_streamed: bool) -> None:
    from gateway.run import _sanitize_gateway_final_response

    consumer = turn._stream_consumer()
    if already_streamed and consumer is not None and consumer.stream_deltas_enabled:
        consumer.on_segment_break()
        return
    explanation = "\n\n".join(part for part in (context, details) if part)
    if explanation:
        send = clarify_context_sink(turn)
        send(_sanitize_gateway_final_response(turn._ctx.source.platform, explanation))

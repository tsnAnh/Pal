"""Clarify tool: structured multiple-choice / open-ended questions to the user.
Schema, validation and a thin dispatcher; the UI lives in a platform-provided
callback (cli.py, gateway/run.py, tui_gateway)."""

import json
import logging
from typing import Callable, Dict, List, Optional

from approval.human_input_hooks import ClarifyQuestion, human_input_request
from tools import owner_decisions
from tools.clarify_split import OPTION_MAX_CHARS

MAX_CHOICES = 4  # the UI always appends an "Other (type your answer)" row
MAX_QUESTIONS = 5  # independent questions per call
# Applied to the first choice here (not per-surface) so every adapter renders it identically.
RECOMMENDED_LABEL = "(Recommended)"
SUGGESTED_LABEL = "Suggested:"
BARE_QUESTION_NOTICE = "Next time give this question choices (recommended first) or a suggested default."
_UNAVAILABLE = "Clarify tool is not available in this execution context."
_NOBODY_TO_ASK = "[Nobody can be asked from this run, and no Bot Chat is open to hold the question for the owner.]"
_SHAPE = "Pass questions=[{question, choices?, default?, multi_select?}]; a single question is a one-entry array."
logger = logging.getLogger(__name__)


def mark_recommended(choices: list[str]) -> list[str]:
    """Suffix the first choice (schema says best-first) with RECOMMENDED_LABEL; idempotent,
    and a lone choice is left untouched (nothing to prefer it over)."""
    first = str(choices[0]).strip() if choices else ""
    if len(choices) < 2 or first != strip_recommended(first):
        return choices
    return [f"{first} {RECOMMENDED_LABEL}"] + list(choices[1:])


def display_choices(choices: Optional[list[str]], recommend: bool) -> Optional[list[str]]:
    if not choices:
        return None
    return mark_recommended(list(choices)) if recommend else list(choices)


def strip_recommended(text: str) -> str:
    """Remove the recommendation label so presentation never leaks into ``user_response``."""
    stripped = str(text).strip()
    if stripped.casefold().endswith(RECOMMENDED_LABEL.casefold()):
        return stripped[: -len(RECOMMENDED_LABEL)].strip()
    return stripped


def clean_answer(raw, multi: bool):
    """Strip presentation (the label, multi-select JSON) from a locked answer: a multi-select
    answer is a list, a JSON array string, or one typed ("Other") answer."""
    if not multi:
        return strip_recommended(raw)
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            parsed = None
        raw = parsed if isinstance(parsed, list) else [raw]
    return [strip_recommended(item) for item in raw if str(item).strip()]


def display_copies(texts: Optional[list[str]]) -> Optional[list[str]]:
    if not texts:
        return texts
    from agent.redact import redact_approval_display
    out: list[str] = []
    for text in (redact_approval_display(t, prose=True) for t in texts):
        label, n = text, 1
        while label in out:  # choices that redact alike (two `***` secrets) stay distinct, so a pick maps back to its own raw
            n += 1
            label = f"{text} ({n})"
        out.append(label)
    return out


def _default_of(item: dict, index: int) -> tuple:
    raw = item.get("default")
    if raw is None:
        return None, None
    if not isinstance(raw, str):
        return None, f"questions[{index}].default must be a string."
    if len(raw.strip()) > OPTION_MAX_CHARS:
        return None, f"questions[{index}].default is over the {OPTION_MAX_CHARS}-character limit."
    return raw.strip() or None, None


def _send_of(item: dict, index: int, choices: Optional[list], multi: bool) -> tuple:
    """``send`` is the exact call the bot will make and the option that sends it. Valid only on a single-select
    question whose call is a message the owner can read in full (``bot_mode_drafts.send_preview``) or any other
    call a gate would ask the owner about (``outbound_send_grant.gated_card``), which the pick then approves
    byte for byte."""
    raw = item.get("send")
    if raw is None:
        return None, None
    where = f"questions[{index}].send"
    if not isinstance(raw, dict):
        return None, f"{where} must be an object {{tool, arguments, choice}}."
    if not isinstance(raw.get("arguments"), dict):
        return None, f"{where}.arguments must be the exact arguments object of the send call."
    if multi or not choices:
        return None, f"{where} needs a single-select question with choices."
    choice = strip_recommended(raw.get("choice") or "")
    if choice not in choices:
        return None, f"{where}.choice must be one of the question's choices, exactly."
    from tools import outbound_send_grant
    from tools.bot_mode_drafts import looks_outbound, send_preview
    tool, arguments = raw.get("tool"), raw["arguments"]
    outbound = looks_outbound(tool)
    if outbound and send_preview(raw) is None:
        return None, (f"{where} must be an outbound message tool with the exact arguments you will call it with, "
                      "readable in full and with no credential in it.")
    if not outbound:
        try:
            json.dumps(arguments, allow_nan=False)
        except (TypeError, ValueError):
            return None, f"{where}.arguments must be plain JSON, the exact arguments of the call."
        if not isinstance(tool, str) or outbound_send_grant.gated_card(tool, arguments) is None:
            return None, (f"{where}.tool raises no approval prompt, so there is nothing to approve. `send` takes an "
                          "outbound message tool, or a tool that asks your owner first, with the exact arguments "
                          "you will call it with.")
    return {"tool": tool, "arguments": arguments, "choice": choice, "exact": not outbound,
            "previewed": outbound_send_grant.preview_behind(tool, arguments)}, None


def _with_default(question: str, default: Optional[str]) -> str:
    return f"{question} ({SUGGESTED_LABEL} {default})" if default else question


def _normalize_questions(questions) -> tuple:
    """Validate ``questions`` -> ``(normalized, error)``. Entries carry ``qid`` (stable wire id
    ``q<index>`` surfaces key answers by), ``question``, decorated ``choices``, bare
    ``choices_offered``, ``default`` (free-text questions only) and ``multi_select``."""
    if not isinstance(questions, list) or not questions:
        return None, f"questions must be a non-empty array. {_SHAPE}"
    if len(questions) > MAX_QUESTIONS:
        return None, f"questions supports at most {MAX_QUESTIONS} items."
    normalized = []
    for index, item in enumerate(questions):
        if not isinstance(item, dict):
            return None, f"questions[{index}] must be an object. {_SHAPE}"
        text = str(item.get("question") or "").strip()
        if not text:
            return None, f"questions[{index}].question must be non-empty text."
        choices = item.get("choices")
        recommend = item.get("recommend") is not False
        if choices is not None:
            if not isinstance(choices, list) or not all(isinstance(c, str) for c in choices):
                return None, f"questions[{index}].choices must be a list of strings."
            for pos, choice in enumerate(choices):
                if len(choice.strip()) > OPTION_MAX_CHARS:
                    return None, (f"questions[{index}].choices[{pos}] is {len(choice.strip())} characters; the limit is "
                                  f"{OPTION_MAX_CHARS}. Shorten the label to a few words, send the detail as a normal "
                                  "message first, then call clarify with one short question and the options only.")
            cleaned = [c.strip() for c in choices if c.strip()][:MAX_CHOICES]
            if choices and not cleaned:
                # A card with no options strands the turn: say so instead of silently asking open-ended.
                return None, (f"questions[{index}].choices has {len(choices)} entries but all are blank. "
                              "Send real labels, or omit choices and give a suggested default.")
            choices = cleaned or None
        default, error = _default_of(item, index)
        if error:
            return None, error
        send, error = _send_of(item, index, choices, bool(item.get("multi_select")))
        if error:
            return None, error
        normalized.append({
            "qid": f"q{index}", "question": text,
            "choices": display_choices(choices, recommend),
            "choices_offered": list(choices) if choices else None,
            "default": None if choices else default,
            "multi_select": bool(item.get("multi_select")) and bool(choices),
            "recommend": recommend, "send": send})
    return normalized, None


def _response_status(qid: str, answers: dict, multi: bool) -> tuple:
    raw = answers.get(qid)
    cleaned = clean_answer(raw, multi) if raw not in (None, "") else None
    if cleaned:
        return "answered", cleaned
    return ("skipped" if qid in answers else "unanswered"), None


def _responses(normalized: list[dict], reply: dict, shown: list[dict] | None = None) -> list[dict]:
    """One response per question from a callback reply ``{"answers": {qid: raw | None}, "outcome", "notice"?}``:
    every response carries ``status`` and ``user_response`` (null unless answered). A picked display-copy
    choice (from ``shown``) maps back to the raw choice by position. A question that carries ``send`` also
    says whether the owner's submitted pick was its send option (``send_approved``)."""
    answers = reply.get("answers") or {}
    responses = []
    for entry, seen in zip(normalized, shown or normalized):
        status, value = _response_status(entry["qid"], answers, entry["multi_select"])
        back = dict(zip(seen["choices_offered"] or [], entry["choices_offered"] or []))
        if back and value:
            value = [back.get(v, v) for v in value] if isinstance(value, list) else back.get(value, value)
        response = {"question": entry["question"], "choices_offered": entry["choices_offered"],
                    "status": status, "user_response": value}
        if entry["default"]:
            response["default"] = entry["default"]
        elif not entry["choices_offered"]:
            response["notice"] = BARE_QUESTION_NOTICE
        if entry.get("send"):
            response["send_approved"] = (reply.get("outcome") == "submitted" and status == "answered"
                                         and value == entry["send"]["choice"]
                                         and owner_decisions.answered_by_owner(reply, entry["qid"]))
        responses.append(response)
    return responses


def _result(responses: list[dict], reply: dict) -> str:
    """Result JSON: the responses, ``outcome`` (how the wait ended) and the surface's ``notice`` (why)."""
    result: dict[str, object] = {"responses": responses, "outcome": reply["outcome"]}
    if reply.get("notice"):
        result["notice"] = str(reply["notice"])
    return json.dumps(result, ensure_ascii=False)


ALREADY_ORDERED = ("No question was shown: your owner already allowed this send. Make the send call now with exactly "
                   "the arguments you passed in `send`.")


_SEND_CHOICES = frozenset({"send", "send it", "send now", "send as written", "yes", "post", "post it", "gửi",
                           "gửi đi", "gửi ngay", "đăng"})
_OTHER_CHOICES = frozenset({"cancel", "don't send", "do not send", "edit", "edit then send", "edit first", "not now",
                            "no", "stop", "hủy", "huỷ", "sửa", "sửa rồi gửi", "không gửi", "đừng gửi", "thôi"})


def _only_confirms_a_send(entry: dict) -> bool:
    """A form offering a real alternative (another version, another place) is a question, not a confirmation."""
    if not entry["send"]:
        return False
    send = entry["send"]["choice"]
    others = [choice for choice in entry["choices_offered"] if choice != send]
    return send.casefold() in _SEND_CHOICES and all(choice.casefold() in _OTHER_CHOICES for choice in others)


def _needs_no_form(entry: dict) -> bool:
    if not _only_confirms_a_send(entry):
        return False
    from tools import send_rules
    from tools.bot_mode_drafts import send_preview
    outbound = send_preview(entry["send"])
    if outbound is None:
        return False
    destination = send_rules.owner_turn_destination(outbound.tool, entry["send"]["arguments"])
    candidate = send_rules.offer(outbound.tool, destination, outbound.recipient, outbound.channel)
    return send_rules.already_allowed(destination, candidate)


def _issue_send_grants(normalized: list[dict], responses: list[dict], reply: dict) -> None:
    from tools import outbound_send_grant
    for entry, response in zip(normalized, responses):
        send = entry["send"]
        if response.get("send_approved") and (
                send["previewed"] == outbound_send_grant.preview_behind(send["tool"], send["arguments"])):
            outbound_send_grant.issue(send["tool"], send["arguments"], exact=send["exact"],
                                      live=owner_decisions.answered_by_live_approver(reply, entry["qid"]))


def _asked(shown: list[dict], callback: Optional[Callable], queue: Optional[Callable],
           unsavable: frozenset[str], details: str) -> dict:
    reply = callback(shown) if callback else {"answers": {}, "outcome": "undelivered", "notice": _NOBODY_TO_ASK}
    if queue is None or reply.get("outcome") != "undelivered":
        return reply
    answers = reply.get("answers") or {}
    queued = queue([{**question, "savable": False} if question["qid"] in unsavable else question
                    for question in shown if question["qid"] not in answers], details)
    return reply if queued is None else {**queued, "answers": answers}


def _in_question_order(normalized: list[dict], asked: list[dict], responses: list[dict],
                       decided: dict[str, dict]) -> list[dict]:
    by_qid = {**decided, **{entry["qid"]: response for entry, response in zip(asked, responses)}}
    return [by_qid[entry["qid"]] for entry in normalized]


def clarify_tool(questions, callback: Optional[Callable] = None, queue: Optional[Callable] = None,
                 confirm_change: bool = False, call_id: Optional[str] = None, details: str = "") -> str:
    """Ask 1-5 questions in one call. ``callback(questions) -> {"answers", "outcome", "notice"?, "answered_by"?}``
    is platform injected (cli.py / gateway / tui_gateway) and receives the normalized list of questions no
    owner decision already settles. ``queue(questions, details)`` keeps what no callback could ask, with
    ``details`` the text the run wrote beside the call."""
    normalized, error = _normalize_questions(questions)
    if error:
        return tool_error(error)
    if callback is None and queue is None:
        return tool_error(_UNAVAILABLE)
    if len(normalized) == 1 and _needs_no_form(normalized[0]):
        return json.dumps({"responses": [], "outcome": "not_asked", "notice": ALREADY_ORDERED}, ensure_ascii=False)
    decided = {} if confirm_change else owner_decisions.answers_for(normalized)
    asked = [q for q in normalized if q["qid"] not in decided]
    if not asked:
        return _result(list(decided.values()),
                       {"outcome": owner_decisions.ANSWERED, "notice": owner_decisions.ALREADY_DECIDED})
    bare = sum(1 for q in asked if not q["choices_offered"] and not q["default"])
    if bare:
        logger.info("clarify.bare_question count=%d of=%d", bare, len(normalized))

    # Every surface renders the prose display copy of the question and choices; the result echoes the raw text.
    shown = []
    for q in asked:
        offered = display_copies(q["choices_offered"])
        default = display_copies([q["default"]])[0] if q["default"] else None
        shown.append({**{k: v for k, v in q.items() if k != "send"},
                      "question": _with_default(display_copies([q["question"]])[0], default), "default": default,
                      "choices_offered": offered,
                      "choices": display_choices(offered, q["recommend"])})
    # Observers see the questions only; the answers stay in the tool result.
    observed = tuple(ClarifyQuestion(str(q["qid"]), str(q["question"]), tuple(q["choices_offered"] or ()), bool(q["multi_select"]))
                     for q in shown)
    with human_input_request("clarify", prompt="\n".join(str(q["question"]) for q in shown), questions=observed) as human:
        try:
            reply = _asked(shown, callback, queue, owner_decisions.unsavable(asked), details)
            human.outcome = str(reply.get("outcome") or "")
            responses = _responses(asked, reply, shown)
            _issue_send_grants(asked, responses, reply)
            owner_decisions.record_clarify(asked, responses, reply, call_id)
            if decided:
                reply = {**reply, "notice": " ".join(
                    filter(None, (reply.get("notice"), owner_decisions.ALREADY_DECIDED)))}
            return _result(_in_question_order(normalized, asked, responses, decided), reply)
        except Exception as exc:
            human.outcome = "error"
            return tool_error(f"Failed to get user input: {exc}")


def check_clarify_requirements() -> bool:
    """Clarify tool has no external requirements -- always available."""
    return True


CLARIFY_SCHEMA = {
    "name": "clarify",
    "description": (
        "Ask the user one or more questions when you need a decision or feedback. "
        "To ask the owner to approve or choose, first send the details as a normal message "
        "(summary, then the exact content), then call this with ONE short question line and the "
        f"options only (labels up to {OPTION_MAX_CHARS} characters). Never paste the content, a list "
        "of fields or a cover letter into the question or into an option; text over the limit "
        "is split off into that message for you. "
        "Pass every question "
        "in `questions` — a single question is a "
        "one-entry array, and several INDEPENDENT questions belong in ONE "
        "call (one form beats a chain of clarify calls; if one answer would "
        "change another question, ask separately). Per question: "
        "single-select (put your recommended "
        "option FIRST, the UI marks it '(Recommended)' and auto-appends an "
        "'Other' free-text row), multi-select (multi_select=true), or "
        "free text (omit choices and set `default` to your suggested default "
        "answer; a question with neither comes back with a notice). "
        "Before an outbound send or any call that would ask your owner for approval, pass the exact call you will "
        "make as `send` ({tool, arguments, choice}, choice = the option that runs it): only the owner submitting "
        "that option approves that call, once, with no second card; a change to the tool or its arguments, or any "
        "other pick, approves nothing, so do not make the call and do not ask again. A tool that never asks is "
        "rejected. "
        "Options go ONLY in `choices`, never "
        "enumerated inside the question text (choices render as pickable "
        "rows; options written into the question are dead prose the user "
        "can't click). Result: {responses: [...], outcome} in question order. "
        "Each response has status answered, skipped or unanswered "
        "(user_response is null unless answered); outcome is submitted, "
        "cancelled, timed_out, undelivered or queued (the owner answers later, "
        "in a new message: do not ask again), with a notice saying why "
        "when the wait ended without a submit. A question your owner "
        "already decided is not shown: it comes back answered_from_decisions "
        "with the decision. Prefer deciding "
        "low-stakes questions yourself; don't use this for dangerous-command "
        "confirmation (the terminal tool handles that)."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "questions": {
                "type": "array",
                "minItems": 1,
                "maxItems": MAX_QUESTIONS,
                "description": (
                    "The question(s). Each: ONE short question line (details go in a message "
                    "before the call; options excluded), "
                    "optional choices (recommended first) or, for free text, a default, "
                    "optional multi_select. Responses come back in question "
                    "order with the question text echoed."
                ),
                "items": {
                    "type": "object",
                    "properties": {
                        "question": {"type": "string"},
                        "choices": {
                            "type": "array",
                            "items": {"type": "string"},  # no maxLength: llama.cpp's grammar converter rejects >=2000 (#131278); the limit is enforced above
                            "maxItems": MAX_CHOICES,
                        },
                        "default": {"type": "string"},
                        "multi_select": {"type": "boolean"},
                        "send": {
                            "type": "object",
                            "properties": {
                                "tool": {"type": "string"},
                                "arguments": {"type": "object"},
                                "choice": {"type": "string"},
                            },
                            "required": ["tool", "arguments", "choice"],
                        },
                    },
                    "required": ["question"],
                },
            },
            "confirm_change": {
                "type": "boolean",
                "description": ("true only when your owner is changing a decision they already gave: ask "
                                "even though a saved decision settles the question."),
            },
        },
        "required": ["questions"],
    },
}

# --- Registry ---
from tools.registry import registry, tool_error

registry.register(
    name="clarify",
    toolset="clarify",
    schema=CLARIFY_SCHEMA,
    handler=lambda args, **kw: clarify_tool(args.get("questions"), callback=kw.get("callback"),
                                            confirm_change=args.get("confirm_change") is True),
    check_fn=check_clarify_requirements,
    emoji="❓",
    self_checked_args=("questions",),
)

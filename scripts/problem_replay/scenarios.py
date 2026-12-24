from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from .case import Case, Layer, made_up_text
from .report import BlackBox, Entry, Mark, Missing

TURN = "t1"
PROMPT = "p1"
OWNER_CARDS = {"clarify": "clarify", "approval": "approval"}
LOOKAHEAD_MS = 10_000
BESIDE_MS = 3_000
CLARIFY_ANSWER = '{"responses": [{"question": "Which?", "status": "answered", "user_response": ["b"]}]}'
IGNORED_EVENTS = frozenset({"input.absorbed", "message.complete", "session.info", "error", "connection.request",
                            "connection.update"})
NEEDS_PAGE = frozenset({"approval.request", "approval.settled", "session.replay_gap"})


@dataclass(frozen=True, slots=True)
class Finding:
    scenario: str
    signature: dict
    at: int


@dataclass(frozen=True, slots=True)
class Scenario:
    id: str
    detect: Callable[[BlackBox], Finding | None]
    build: Callable[[BlackBox, Finding], Case]


def _length(data: dict) -> int | None:
    text = data.get("text")
    return text.get("length") if isinstance(text, dict) and isinstance(text.get("length"), int) else None


def _at(box: BlackBox, mark: Mark, kind: str) -> Entry | None:
    return next((e for e in box.entries if e.kind == kind and e.t == mark.at), None)


def _removed_card(box: BlackBox) -> Finding | None:
    for mark in box.marks:
        removed = _at(box, mark, "row")
        if mark.kind == "rowVanished" and removed and removed.data.get("kind") in {"clarify", "clarifyAnswered"}:
            return Finding("clarify-card-vanishes", {"mark": mark.kind, "row": removed.data["kind"]}, mark.at)
    return None


def _lost_draft(box: BlackBox) -> Finding | None:
    for mark in box.marks:
        arrival = _at(box, mark, "server")
        if mark.kind not in {"textNeverDrawn", "textDrawnLate"} or not arrival or arrival.data.get("name") != "message.interim":
            continue
        later = {e.data.get("name") for e in box.entries if e.kind == "server" and 0 < e.t - mark.at <= LOOKAHEAD_MS}
        if "clarify.request" in later:
            return Finding("draft-beside-card-vanishes", {"mark": mark.kind, "after": "message.interim",
                                                          "then": "clarify.request"}, mark.at)
    return None


def _empty_beside_card(box: BlackBox) -> Finding | None:
    rows = [e for e in box.entries if e.kind == "row" and e.data.get("change") in {"drawn", "changed"}]
    for empty in rows:
        if empty.data.get("kind") != "assistant" or _length(empty.data) != 0:
            continue
        card = next((r for r in rows if r.data.get("kind") in OWNER_CARDS and 0 <= r.t - empty.t <= BESIDE_MS), None)
        if card:
            return Finding("words-beside-card-not-sent", {"empty": "assistant", "beside": card.data["kind"]}, empty.t)
    return None


def _expanded_text(box: BlackBox) -> Finding | None:
    for mark in box.marks:
        row = _at(box, mark, "row")
        if mark.kind != "sentTextChanged" or not row or row.data.get("kind") != "user":
            continue
        sent = next((e for e in box.entries if e.kind == "send" and e.data.get("key") == row.data.get("submission")), None)
        shown, typed = _length(row.data), _length(sent.data) if sent else None
        if shown is not None and typed is not None and shown > typed:
            return Finding("typed-text-stored-expanded", {"mark": mark.kind, "grew": True}, mark.at)
    return None


def _tap_without_keyboard(box: BlackBox) -> Finding | None:
    mark = next((m for m in box.marks if m.kind == "inputTapNoFocus" and m.key == "composer"), None)
    return Finding("composer-tap-no-keyboard", {"mark": mark.kind, "input": "composer"}, mark.at) if mark else None


def _slice(box: BlackBox, at: int, lookahead: int) -> list[Entry]:
    seen = [i for i, e in enumerate(box.entries) if e.t <= at]
    turns = [i for i in seen if _is(box.entries[i], "message.start")]
    turn = turns[-1] if turns else (seen[-1] if seen else 0)
    before = turns[-2] if len(turns) > 1 else -1
    sends = [i for i in seen if before < i < turn and box.entries[i].kind == "send"]
    return [e for e in box.entries[(sends[-1] if sends else turn):] if e.t <= at + lookahead]


def _is(entry: Entry, name: str) -> bool:
    return entry.kind == "server" and entry.data.get("name") == name


def _steps(entries: list[Entry]) -> tuple[list[dict], list[str]]:
    steps: list[dict] = []
    approximations: list[str] = []
    names = [e.data.get("name") if e.kind == "server" else None for e in entries]
    open_tools: list[tuple[str, str]] = []
    segment = 0
    for index, entry in enumerate(entries):
        name = names[index]
        if entry.kind == "send":
            key = str(entry.data.get("key", "s-1"))
            steps.append({"echo": {"text": made_up_text(_length(entry.data) or 12, key), "submission": key}})
        elif entry.kind == "page":
            cause = entry.data.get("cause")
            if cause in {"reconnect", "resync"}:
                raise Missing("stored page", f"the recording keeps a {cause} page as a row count only, "
                                             "so the page the app loaded cannot be rebuilt")
            approximations.append(f"{cause} page ignored (row count only)")
        elif name in NEEDS_PAGE:
            raise Missing("event payload", f"the recording keeps {name} as a name only and this tool has no "
                                           "wire shape for it yet")
        elif name == "message.start":
            steps.append({"event": {"type": name, "payload": {"turn_id": TURN}}})
        elif name == "message.interim":
            text = made_up_text(_length(entry.data) or 24, f"interim-{segment}")
            steps.append({"event": {"type": name, "payload": {"text": text, "already_streamed": False,
                                                              "turn_id": TURN, "segment": segment}}})
            segment += 1
        elif name == "tool.start":
            ahead = [n for n in names[index + 1:] if n in {"tool.start", "tool.complete", "message.start", "clarify.request"}]
            tool = (f"call-{len(open_tools) + 1}", "clarify" if ahead[:1] == ["clarify.request"] else "terminal")
            open_tools.append(tool)
            steps.append({"event": {"type": name, "payload": {"tool_id": tool[0], "name": tool[1]}}})
        elif name == "tool.complete" and open_tools:
            tool_id, tool_name = open_tools.pop()
            result = CLARIFY_ANSWER if tool_name == "clarify" else '{"exit_code": 0}'
            steps.append({"event": {"type": name, "payload": {"tool_id": tool_id, "name": tool_name, "result": result}}})
        elif name == "clarify.request":
            steps.append({"event": {"type": name, "payload": {
                "kind": "clarify", "prompt_id": PROMPT, "execution_generation": 1, "question": "Which?",
                "choices": ["a", "b"]}}})
        elif name == "clarify.settled":
            steps.append({"event": {"type": name, "payload": {"prompt_id": PROMPT}}})
        elif name in IGNORED_EVENTS:
            approximations.append(f"{name} ignored (name only)")
    if not any(s.get("event", {}).get("type") == "clarify.request" for s in steps):
        raise Missing("clarify request", "the recording has no clarify.request before the problem")
    return steps, sorted(set(approximations))


def _timeline_case(box: BlackBox, finding: Finding, expect: Callable[[list[dict]], dict], lookahead: int) -> Case:
    steps, approximations = _steps(_slice(box, finding.at, lookahead))
    return Case(finding.scenario, Layer.TIMELINE, finding.signature, {"steps": steps, "expect": expect(steps)},
                tuple(approximations))


def _card_case(box: BlackBox, finding: Finding) -> Case:
    return _timeline_case(box, finding, lambda steps: {"cardStays": True}, 0)


def _draft_case(box: BlackBox, finding: Finding) -> Case:
    def expect(steps: list[dict]) -> dict:
        draft = next(s["event"]["payload"]["text"] for s in steps if s.get("event", {}).get("type") == "message.interim")
        return {"cardStays": True, "finalContains": [f"A:{draft}"]}

    return _timeline_case(box, finding, expect, LOOKAHEAD_MS)


def _words_case(box: BlackBox, finding: Finding) -> Case:
    beside = finding.signature["beside"]
    asking = {"clarify": ("clarify", None), "approval": ("terminal", '{"status": "approval_required"}')}[beside]
    rows: list[dict] = [{"role": "user", "text": made_up_text(24, "ask")},
                        {"role": "assistant", "text": "", "commentary": made_up_text(48, "words"),
                         "calls": [{"id": "c1", "name": asking[0]}]}]
    if asking[1]:
        rows.append({"role": "tool", "call": "c1", "name": asking[0], "result": asking[1]})
    return Case(finding.scenario, Layer.SERVER, finding.signature, {"kind": "stored-vs-sent", "rows": rows})


def _typed_case(box: BlackBox, finding: Finding) -> Case:
    return Case(finding.scenario, Layer.SERVER, finding.signature, {
        "kind": "typed-vs-stored", "typed": "summarize @file:notes.txt", "files": {"notes.txt": made_up_text(20, "file")}})


def _tap_case(box: BlackBox, finding: Finding) -> Case:
    return Case(finding.scenario, Layer.TAP, finding.signature, {"kind": "tap-focus", "input": "composer"})


# The server bug leaves no mark, so it is tried last: a recording the app marked is replayed as what it marked.
SCENARIOS = (
    Scenario("clarify-card-vanishes", _removed_card, _card_case),
    Scenario("draft-beside-card-vanishes", _lost_draft, _draft_case),
    Scenario("typed-text-stored-expanded", _expanded_text, _typed_case),
    Scenario("composer-tap-no-keyboard", _tap_without_keyboard, _tap_case),
    Scenario("words-beside-card-not-sent", _empty_beside_card, _words_case),
)


def replay(box: BlackBox) -> tuple[Finding, Case]:
    for scenario in SCENARIOS:
        if finding := scenario.detect(box):
            return finding, scenario.build(box, finding)
    if box.marks:
        kinds = ", ".join(sorted({m.kind for m in box.marks}))
        raise Missing("scenario", f"no replay yet for what the recording marked ({kinds}) in this shape")
    raise Missing("problem", "the recording shows no mark and no known shape, so there is nothing to replay")

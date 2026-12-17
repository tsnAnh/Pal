"""An answered queued question shows the settled clarify card an in-turn ask leaves, where the answer arrived.

The owner's answer comes back to the asking bot as an internal row in the Bot Chat. Clients hide internal rows, so
without a card the answer left nothing behind. The timeline turns that row into the same ``clarify`` entry (tool
call id, result JSON) every client already renders as an answered form, and a queued ask that has not been answered
yet leaves no "Skipped" card at its own position.

Failure cases: a row the owner typed with the same words, a malformed row, a free-text answer with separators and
line breaks, a secret in the question, an ask the owner skipped or let expire.
"""
import json

import pytest

from tests.fixtures.storage_seed import seed_messages, seed_session

from gateway.clarify_queue import Origin, Question, _answer_line, _message
from gateway.response_filters import INTERNAL_NOTIFICATION_DISPLAY_KIND

PROMPT = "cq-0123456789abcdef"
EXPIRED = "none. The question expired before the owner answered."


class _Transcript:
    def __init__(self, store):
        self.messages = store.messages
        self._store = store

    def append_message(self, session_id, role, content, **fields):
        return seed_messages(self._store, session_id, {"role": role, "content": content, **fields})[0]


@pytest.fixture
def db(tmp_path):
    from persistence_assembly import open_persistence, profile_scope
    store = open_persistence(profile_scope(home=tmp_path))
    seed_session(store, "s1", "tui")
    yield _Transcript(store)
    store.close()


def _timeline(db, tmp_path):
    from gateway.session_timeline import load_timeline
    return list(load_timeline(str(tmp_path), db.messages, "s1", str(tmp_path)).entries)


def _record(question="Which color?", choices=("blue", "green"), multi=False, origin=Origin.CRON):
    return Question(prompt_id=PROMPT, batch_id="b" * 16, position=0, origin=origin, question=question,
                    choices=tuple(choices), multi_select=multi, created_at=0.0, expires_at=None, remind_at=None)


def _answer_row(db, record, answer):
    db.append_message("s1", "user", _message(record, _answer_line(record, answer), 0),
                      display_kind=INTERNAL_NOTIFICATION_DISPLAY_KIND)


def _cards(entries):
    return [entry for entry in entries if any(tool["name"] == "clarify" for tool in entry.get("tools", ()))]


def _result(card):
    return json.loads(card["tools"][0]["result"])


def test_the_answer_row_becomes_the_settled_card_at_its_own_position(db, tmp_path):
    db.append_message("s1", "user", "start the report")
    db.append_message("s1", "assistant", "On it.")
    _answer_row(db, _record(), "green")
    db.append_message("s1", "assistant", "Continuing with green.")
    entries = _timeline(db, tmp_path)
    assert [(entry["role"], entry["text"]) for entry in entries] == [
        ("user", "start the report"), ("assistant", "On it."), ("assistant", ""),
        ("assistant", "Continuing with green.")]
    card = entries[2]
    assert [tool["call_id"] for tool in card["tools"]] == [PROMPT]
    assert "display_kind" not in card and card["row_id"] == 3
    assert _result(card) == {"outcome": "submitted", "responses": [
        {"question": "Which color?", "status": "answered", "user_response": "green"}]}


def test_a_multi_select_answer_keeps_every_pick(db, tmp_path):
    _answer_row(db, _record("Which days?", ("mon", "tue", "wed"), multi=True), "1,3")
    [card] = _cards(_timeline(db, tmp_path))
    assert _result(card)["responses"][0]["user_response"] == ["mon", "wed"]


def test_a_typed_answer_with_separators_and_line_breaks_stays_one_pick(db, tmp_path):
    typed = "Do A; then B\nand keep [C] open"
    _answer_row(db, _record(), typed)
    [card] = _cards(_timeline(db, tmp_path))
    assert _result(card)["responses"][0]["user_response"] == typed


def test_a_skipped_answer_reads_as_skipped_and_an_expired_one_as_unanswered(db, tmp_path):
    _answer_row(db, _record(), "")
    db.append_message("s1", "user", _message(_record(), EXPIRED, 0), display_kind=INTERNAL_NOTIFICATION_DISPLAY_KIND)
    skipped, expired = (_result(card) for card in _cards(_timeline(db, tmp_path)))
    assert skipped["responses"] == [{"question": "Which color?", "status": "skipped", "user_response": None}]
    assert skipped["outcome"] == "submitted"
    assert expired["responses"] == [{"question": "Which color?", "status": "unanswered", "user_response": None}]
    assert expired["outcome"] == "timed_out"


def test_a_webhook_question_card_carries_the_question_without_the_untrusted_notice(db, tmp_path):
    _answer_row(db, _record("Approve the refund?", ("yes", "no"), origin=Origin.WEBHOOK), "no")
    [card] = _cards(_timeline(db, tmp_path))
    assert _result(card)["responses"][0]["question"] == "Approve the refund?"


def test_a_secret_in_the_question_is_not_shown_in_the_card(db, tmp_path):
    secret = "ghp_" + "a1B2c3D4e5F6g7H8i9J0"
    _answer_row(db, _record(f"Use token {secret} for the push?"), "blue")
    [card] = _cards(_timeline(db, tmp_path))
    assert secret not in card["tools"][0]["result"]


def test_the_same_words_typed_by_the_owner_are_not_turned_into_a_card(db, tmp_path):
    db.append_message("s1", "user", _message(_record(), "green", 0))
    entries = _timeline(db, tmp_path)
    assert [entry["role"] for entry in entries] == ["user"] and not _cards(entries)


def test_a_malformed_internal_row_stays_a_hidden_notice(db, tmp_path):
    db.append_message("s1", "user", "[Answer from the owner to your question]\nQuestion id: nope",
                      display_kind=INTERNAL_NOTIFICATION_DISPLAY_KIND)
    [entry] = _timeline(db, tmp_path)
    assert entry["role"] == "user" and entry["display_kind"] == INTERNAL_NOTIFICATION_DISPLAY_KIND


def test_a_queued_ask_leaves_no_skipped_card_before_its_answer(db, tmp_path):
    queued = json.dumps({"responses": [{"question": "Which color?", "choices_offered": ["blue", "green"],
                                        "status": "unanswered", "user_response": None}],
                         "outcome": "queued", "notice": "[Queued for the owner]"})
    db.append_message("s1", "user", "ask the owner")
    db.append_message("s1", "assistant", "", tool_calls=[{
        "id": "c1", "type": "function", "function": {"name": "clarify", "arguments": "{}"}}])
    db.append_message("s1", "tool", queued, tool_call_id="c1", tool_name="clarify")
    db.append_message("s1", "assistant", "Waiting for the owner.")
    _answer_row(db, _record(), "blue")
    entries = _timeline(db, tmp_path)
    [card] = _cards(entries)
    assert card["tools"][0]["call_id"] == PROMPT and _result(card)["responses"][0]["user_response"] == "blue"
    assert [(entry["role"], entry["text"]) for entry in entries] == [
        ("user", "ask the owner"), ("assistant", "Waiting for the owner."), ("assistant", "")]


def test_a_queued_call_keeps_the_questions_a_saved_decision_already_answered(db, tmp_path):
    mixed = json.dumps({"responses": [
        {"question": "Which color?", "status": "answered", "user_response": "blue"},
        {"question": "Which days?", "choices_offered": ["mon", "tue"], "status": "unanswered", "user_response": None}],
        "outcome": "queued", "notice": "[Queued for the owner]"})
    db.append_message("s1", "user", "ask the owner")
    db.append_message("s1", "assistant", "", tool_calls=[{
        "id": "c1", "type": "function", "function": {"name": "clarify", "arguments": "{}"}}])
    db.append_message("s1", "tool", mixed, tool_call_id="c1", tool_name="clarify")
    [card] = _cards(_timeline(db, tmp_path))
    assert [(r["question"], r["status"]) for r in _result(card)["responses"]] == [("Which color?", "answered")]


def test_a_clarify_the_owner_answered_in_the_turn_keeps_its_card(db, tmp_path):
    answered = json.dumps({"responses": [{"question": "Which color?", "status": "answered",
                                          "user_response": "blue"}], "outcome": "submitted"})
    db.append_message("s1", "user", "ask me")
    db.append_message("s1", "assistant", "", tool_calls=[{
        "id": "c1", "type": "function", "function": {"name": "clarify", "arguments": "{}"}}])
    db.append_message("s1", "tool", answered, tool_call_id="c1", tool_name="clarify")
    [card] = _cards(_timeline(db, tmp_path))
    assert card["tools"][0]["call_id"] == "c1" and _result(card)["responses"][0]["user_response"] == "blue"

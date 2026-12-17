"""An owner message in transfer to a running turn that the gateway loses is delivered exactly once: its text
is in the transcript (the steer row carries the admission id) or it runs as its own turn, never both."""
import pytest

from persistence.sqlite.authority._admission_store import (
    admit_session_input, claim_session_input, find_session_admission, get_session_admission,
    recover_session_inputs, steer_session_input,
)
from persistence.sqlite.authority._runtime_ends import begin_runtime_epoch
from persistence.sqlite.conversation._store.messages import append_message
from persistence.sqlite.conversation._store.sessions import create_session
from persistence.sqlite.conversation._store.titles import set_session_title


def _db_with_transfer(backend, scope_a, title="Bot Chat"):
    db = backend.open(scope_a).holder()
    create_session(db, "s", source="gui")
    set_session_title(db, "s", title)
    epoch = begin_runtime_epoch(db, instance_id="first")
    for request_id in ("running", "owner-follow-up"):
        admit_session_input(db, epoch=epoch, principal_id="human", session_id="s", request_id=request_id,
                            payload={"text": request_id})
    running = claim_session_input(db, epoch=epoch, session_id="s")
    follow_up = find_session_admission(db, principal_id="human", session_id="s", request_id="owner-follow-up")
    steer_session_input(db, epoch=epoch, admission_id=follow_up["admission_id"], generation=running["generation"])
    return db, follow_up["admission_id"]


def _restart(db):
    recover_session_inputs(db, epoch=begin_runtime_epoch(db, instance_id="second"))


def test_a_transfer_whose_text_never_reached_the_transcript_is_queued_again_exactly_once(backend, scope_a):
    db, admission_id = _db_with_transfer(backend, scope_a)
    _restart(db)
    row = get_session_admission(db, admission_id=admission_id)
    assert (row["status"], row["outcome"], row["generation"]) == ("queued", None, None)
    _restart(db)
    assert get_session_admission(db, admission_id=admission_id)["status"] == "queued"


def test_a_transfer_whose_text_reached_the_transcript_is_never_replayed(backend, scope_a):
    db, admission_id = _db_with_transfer(backend, scope_a)
    append_message(db, "s", "user", "[steer marker] owner-follow-up", display_kind="steer",
                   display_metadata={"admission_ids": ["someone-else", admission_id]})
    _restart(db)
    row = get_session_admission(db, admission_id=admission_id)
    assert (row["status"], row["outcome"]) == ("terminal", "interrupted")


def test_a_transfer_in_a_chat_that_is_not_a_bot_chat_is_never_replayed(backend, scope_a):
    db, admission_id = _db_with_transfer(backend, scope_a, title="Plain chat")
    _restart(db)
    row = get_session_admission(db, admission_id=admission_id)
    assert (row["status"], row["outcome"]) == ("terminal", "interrupted")

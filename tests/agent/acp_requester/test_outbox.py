"""Failure cases first: offline mid-flush, duplicate resend after reconnect, restart losing seq or
acks, file content or prompt smuggled into event data, oversize/non-scalar values, upload declined,
prompt crash, sink failure ordering."""

from __future__ import annotations

import hashlib
import os
import stat

import pytest

from agent.acp_requester.models import BridgeDenied, DenyReason, EventKind
from agent.acp_requester.outbox import ChannelOffline, Outbox, UploadGate
from tests.agent.acp_requester.policy_support import ScriptedPrompt


class Channel:
    def __init__(self, fail_after: int | None = None) -> None:
        self.sent = []
        self.fail_after = fail_after

    def send(self, event) -> None:
        if self.fail_after is not None and len(self.sent) >= self.fail_after:
            raise ChannelOffline
        self.sent.append(event)


def test_seq_is_monotonic_per_task_and_survives_restart(tmp_path):
    path = tmp_path / "out" / "events.jsonl"
    outbox = Outbox(path)
    a1 = outbox.append(
        "t1", EventKind.TASK_STARTED, {"offer_id": "o1", "agent": "codex"}
    )
    a2 = outbox.append("t1", EventKind.STATE_CHANGED, {"state": "running"})
    b1 = outbox.append("t2", EventKind.DENIED, {"reason": "revoked"})
    assert (a1.seq, a2.seq, b1.seq) == (1, 2, 1)
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    reopened = Outbox(path)
    assert reopened.append("t1", EventKind.FAILED, {"code": "x"}).seq == 3
    assert [e.seq for e in reopened.pending() if e.task_id == "t1"] == [1, 2, 3]


def test_reconnect_sends_only_the_rest_without_duplicates(tmp_path):
    outbox = Outbox(tmp_path / "e.jsonl")
    for state in ("running", "paused", "running", "failed"):
        outbox.append("t1", EventKind.STATE_CHANGED, {"state": state})
    offline = Channel(fail_after=2)
    assert outbox.flush(offline) == 2
    assert len(outbox.pending()) == 2
    online = Channel()
    assert outbox.flush(online) == 2
    assert [e.seq for e in online.sent] == [3, 4]
    assert outbox.flush(Channel()) == 0


def test_acks_survive_restart_and_are_monotonic(tmp_path):
    path = tmp_path / "e.jsonl"
    outbox = Outbox(path)
    for _ in range(3):
        outbox.append("t1", EventKind.STATE_CHANGED, {"state": "running"})
    outbox.ack("t1", 2)
    outbox.ack("t1", 1)
    reopened = Outbox(path)
    assert [e.seq for e in reopened.pending()] == [3]
    channel = Channel()
    reopened.flush(channel)
    assert [e.seq for e in Outbox(path).pending()] == []


def test_offline_from_the_start_keeps_everything(tmp_path):
    outbox = Outbox(tmp_path / "e.jsonl")
    outbox.append("t1", EventKind.STATE_CHANGED, {"state": "running"})
    assert outbox.flush(Channel(fail_after=0)) == 0
    assert len(outbox.pending()) == 1


@pytest.mark.parametrize(
    ("kind", "data"),
    [
        (EventKind.STATE_CHANGED, {"state": "running", "prompt": "secret task text"}),
        (EventKind.DIFF_READY, {"patch_sha256": "a", "diff": "+ code"}),
        (EventKind.CHECKPOINT_SAVED, {"patch_sha256": "a", "content": "file body"}),
        (EventKind.FAILED, {"code": "x" * 201}),
        (EventKind.CHECKPOINT_SAVED, {"files": ["a.py"]}),
        (EventKind.QUOTA_PAUSED, {"decision": {"nested": 1}}),
    ],
)
def test_event_data_allowlist(tmp_path, kind, data):
    outbox = Outbox(tmp_path / "e.jsonl")
    with pytest.raises(ValueError):
        outbox.append("t1", kind, data)
    assert outbox.pending() == []
    assert (
        not (tmp_path / "e.jsonl").exists() or (tmp_path / "e.jsonl").read_text() == ""
    )


def test_allowed_data_is_accepted(tmp_path):
    outbox = Outbox(tmp_path / "e.jsonl")
    event = outbox.append(
        "t1",
        EventKind.DIFF_READY,
        {"patch_sha256": "ab" * 32, "files": 3, "insertions": 10, "deletions": 2},
    )
    assert event.data["files"] == 3
    assert Outbox(tmp_path / "e.jsonl").pending()[0].data == event.data


def test_upload_goes_out_only_after_yes_with_size_and_hash():
    prompt = ScriptedPrompt()
    received = []
    payload = b"synthetic log bytes"
    UploadGate(prompt).upload("t1", "log", payload, received.append)
    assert received == [payload]
    summary = prompt.seen[0]
    assert (summary.size, summary.sha256) == (
        len(payload),
        hashlib.sha256(payload).hexdigest(),
    )
    assert (summary.task_id, summary.kind) == ("t1", "log")


@pytest.mark.parametrize(
    "prompt", [ScriptedPrompt(answer=False), ScriptedPrompt(raises=True)]
)
def test_upload_declined_or_crashed_never_reaches_sink(prompt):
    received = []
    with pytest.raises(BridgeDenied) as caught:
        UploadGate(prompt).upload("t1", "log", b"x", received.append)
    assert caught.value.reason is DenyReason.UPLOAD_NOT_CONSENTED
    assert received == []

"""Outbound-only event delivery with replay after reconnect, and the consent gate for uploads.

The requester dials out; the hub never connects in. Events are persisted before sending and acked
per task, so a dropped link or a restart resends exactly the unacknowledged tail."""

from __future__ import annotations

import hashlib
import json
import os
import threading
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Protocol

from agent.acp_requester.consent import ConsentPrompt, UploadSummary, require_yes
from agent.acp_requester.models import DenyReason, Event, EventKind

MAX_VALUE_CHARS = 200

EVENT_FIELDS: Mapping[EventKind, frozenset[str]] = {
    EventKind.TASK_STARTED: frozenset({"offer_id", "agent"}),
    EventKind.STATE_CHANGED: frozenset({"state", "reason"}),
    EventKind.CHECKPOINT_SAVED: frozenset({"patch_sha256", "files"}),
    EventKind.DIFF_READY: frozenset(
        {"patch_sha256", "files", "insertions", "deletions"}
    ),
    EventKind.QUOTA_PAUSED: frozenset({"decision", "progress"}),
    EventKind.DENIED: frozenset({"reason"}),
    EventKind.FAILED: frozenset({"code"}),
}


class ChannelOffline(Exception):
    pass


class HubChannel(Protocol):
    def send(self, event: Event) -> None: ...


def _validate(
    kind: EventKind, data: Mapping[str, object]
) -> dict[str, str | int | float | bool]:
    extra = set(data) - EVENT_FIELDS[kind]
    if extra:
        raise ValueError(f"event field not allowed: {sorted(extra)}")
    for value in data.values():
        if not isinstance(value, (str, int, float, bool)):
            raise ValueError("event values are scalars")
        if isinstance(value, str) and len(value) > MAX_VALUE_CHARS:
            raise ValueError("event value too long")
    return dict(data)


class Outbox:
    def __init__(self, path: Path) -> None:
        self._path = path
        self._lock = threading.Lock()
        self._flush_lock = threading.Lock()
        self._events: dict[str, list[Event]] = {}
        self._acked: dict[str, int] = {}
        self._load()

    def _load(self) -> None:
        if not self._path.exists():
            return
        for line in self._path.read_text().splitlines():
            record = json.loads(line)
            if "ack" in record:
                task_id = record["ack"]
                self._acked[task_id] = max(self._acked.get(task_id, 0), record["seq"])
            else:
                event = Event(
                    record["task_id"],
                    record["seq"],
                    EventKind(record["kind"]),
                    record["data"],
                )
                self._events.setdefault(event.task_id, []).append(event)

    def _write(self, record: Mapping[str, object]) -> None:
        self._path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd = os.open(self._path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        with os.fdopen(fd, "a") as handle:
            handle.write(json.dumps(record, sort_keys=True) + "\n")
            handle.flush()
            os.fsync(handle.fileno())

    def append(
        self, task_id: str, kind: EventKind, data: Mapping[str, object]
    ) -> Event:
        clean = _validate(kind, data)
        with self._lock:
            history = self._events.setdefault(task_id, [])
            event = Event(task_id, (history[-1].seq if history else 0) + 1, kind, clean)
            self._write(
                {
                    "task_id": task_id,
                    "seq": event.seq,
                    "kind": kind.value,
                    "data": clean,
                }
            )
            history.append(event)
            return event

    def pending(self) -> list[Event]:
        with self._lock:
            return [
                event
                for task_id in sorted(self._events)
                for event in self._events[task_id]
                if event.seq > self._acked.get(task_id, 0)
            ]

    def ack(self, task_id: str, seq: int) -> None:
        with self._lock:
            if seq <= self._acked.get(task_id, 0):
                return
            self._write({"ack": task_id, "seq": seq})
            self._acked[task_id] = seq

    def flush(self, channel: HubChannel) -> int:
        sent = 0
        with self._flush_lock:
            for event in self.pending():
                try:
                    channel.send(event)
                except ChannelOffline:
                    break
                self.ack(event.task_id, event.seq)
                sent += 1
        return sent


class UploadGate:
    def __init__(self, prompt: ConsentPrompt) -> None:
        self._prompt = prompt

    def upload(
        self, task_id: str, kind: str, payload: bytes, sink: Callable[[bytes], None]
    ) -> None:
        summary = UploadSummary(
            task_id, kind, len(payload), hashlib.sha256(payload).hexdigest()
        )
        require_yes(
            lambda: self._prompt.confirm_upload(summary),
            DenyReason.UPLOAD_NOT_CONSENTED,
        )
        sink(payload)

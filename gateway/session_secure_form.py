"""Pending secure forms of one live session: the owner's private way to hand the bot a secret.

A form lives in memory only, for ``FORM_TTL_S``. The store holds the spec (labels and field names)
and the outcome (a status and Vault handles); submitted values are locals of ``submit`` and are
written to the Vault by ``gateway/secure_form_vault.py`` before they are dropped. They are never
published, journaled, logged or kept.
"""
import asyncio
import logging
import threading
import operator
import time
import uuid
from dataclasses import dataclass, field

from gateway.secure_form_vault import FormRejected, VaultWriteFailed, commit, plan_writes
from persistence.core.errors import AuthorityRefusal
from tools.secure_form_spec import FORM_TTL_S, FormSpec

logger = logging.getLogger(__name__)

_REMEMBERED_SETTLED = 32


@dataclass(eq=False)
class PendingForm:
    form_id: str
    session_id: str
    generation: int
    spec: FormSpec
    prompt: dict
    deadline: float
    event: threading.Event = field(default_factory=threading.Event)
    outcome: dict | None = None
    submitting: bool = False


class SecureFormStore:
    def __init__(self, events, *, clock=time.monotonic, wall=time.time, poll_s: float = 1.0, outlived=operator.ne):
        self.outlived = outlived
        self.events = events
        self.clock = clock
        self.wall = wall
        self.poll_s = poll_s
        self.pending: dict[str, PendingForm] = {}
        self.settled: dict[str, str] = {}

    def register(self, session_id: str, generation: int, spec: FormSpec) -> PendingForm:
        form_id = uuid.uuid4().hex[:12]
        prompt = {"kind": "form", "prompt_id": form_id, "execution_generation": generation, **spec.card(),
                  "expires_at": self.wall() + FORM_TTL_S, "timeout_s": FORM_TTL_S}
        entry = PendingForm(form_id, session_id, generation, spec, prompt, self.clock() + FORM_TTL_S)
        with self.events.lock:
            self.pending[form_id] = entry
            self.events.publish(session_id, dict(prompt), event_type="form.request")
        return entry

    def _settle(self, entry: PendingForm, status: str, handles: dict | None = None, note: str = "") -> bool:
        with self.events.lock:
            if self.pending.get(entry.form_id) is not entry:
                return False
            del self.pending[entry.form_id]
            self.settled[entry.form_id] = status
            while len(self.settled) > _REMEMBERED_SETTLED:
                del self.settled[next(iter(self.settled))]
            entry.outcome = {"status": status, "form_id": entry.form_id, "handles": dict(handles or {}),
                             **({"message": note} if note else {})}
            self.events.publish(entry.session_id, {"prompt_id": entry.form_id, "execution_generation": entry.generation,
                                                   "status": status}, event_type="form.settled")
        entry.event.set()
        return True

    def _expire_if_due(self, entry: PendingForm) -> bool:
        with self.events.lock:
            if entry.submitting or self.clock() < entry.deadline:
                return False
            return self._settle(entry, "expired")

    def wait(self, entry: PendingForm, interrupted=None) -> dict:
        if interrupted is None:
            from tools.context import is_interrupted as interrupted
        from terminal_backends.environment import touch_activity_if_due
        activity = {"last_touch": time.monotonic(), "start": time.monotonic()}
        while not entry.event.wait(self.poll_s):
            touch_activity_if_due(activity, "waiting for the owner's secure form")
            if self._expire_if_due(entry):
                break
            if interrupted():
                with self.events.lock:
                    if not entry.submitting:
                        self._settle(entry, "cancelled")
        return entry.outcome or {"status": "cancelled", "form_id": entry.form_id, "handles": {}}

    def snapshot(self, session_id: str, generation: int | None) -> tuple[dict, ...]:
        with self.events.lock:
            for entry in list(self.pending.values()):
                if entry.session_id != session_id:
                    continue
                if self.outlived(entry.generation, generation) and not entry.submitting:
                    self._settle(entry, "cancelled")
                else:
                    self._expire_if_due(entry)
            return tuple(dict(e.prompt) for e in self.pending.values() if e.session_id == session_id)

    def _find(self, session_id: str, generation: int, prompt_id: str) -> PendingForm | dict:
        entry = self.pending.get(prompt_id)
        if entry is None or entry.session_id != session_id:
            return {"status": "expired" if self.settled.get(prompt_id) == "expired" else "already_resolved"}
        if entry.generation != generation:
            raise AuthorityRefusal("stale_generation")
        if self._expire_if_due(entry):
            return {"status": "expired"}
        if entry.submitting:
            return {"status": "already_resolved"}
        return entry

    def cancel(self, session_id: str, generation: int, prompt_id: str) -> dict:
        with self.events.lock:
            entry = self._find(session_id, generation, prompt_id)
            if isinstance(entry, dict):
                return entry
            self._settle(entry, "cancelled")
            return {"status": "cancelled"}

    async def submit(self, session_id: str, generation: int, prompt_id: str, values: dict) -> dict:
        with self.events.lock:
            entry = self._find(session_id, generation, prompt_id)
            if isinstance(entry, dict):
                return entry
            try:
                writes = plan_writes(entry.spec, values)
            except FormRejected:
                return {"status": "failed"}
            entry.submitting = True
        committed = None
        try:
            committed = await asyncio.to_thread(commit, writes)
        except VaultWriteFailed:
            pass
        finally:
            del writes, values
            with self.events.lock:
                entry.submitting = False
        if committed is None:
            return {"status": "failed"}
        if not self._settle(entry, "submitted", committed.handles, committed.note):
            return {"status": "already_resolved"}
        return {"status": "submitted", "handles": committed.handles,
                **({"message": committed.note} if committed.note else {})}

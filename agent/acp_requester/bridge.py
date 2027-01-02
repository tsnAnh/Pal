"""Requester-side task lifecycle: a hub offer becomes one consented, confined ACP session whose
result reaches a forge only through a reviewed, digest-bound publication. Anything unsupported,
offline or revoked pauses or denies; no path falls back to another agent or to an unconfined run."""

from __future__ import annotations

import contextlib
import subprocess
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from agent.acp_requester.confinement import Confinement, NetworkPolicy
from agent.acp_requester.consent import ConsentPrompt, obtain_task_consent
from agent.acp_requester.grants import (
    AuthorizedOffer,
    Clock,
    GrantStore,
    OfferAuthorizer,
)
from agent.acp_requester.models import (
    TERMINAL_STATES,
    TRANSITIONS,
    BridgeDenied,
    DenyReason,
    EventKind,
    PauseReason,
    RepoId,
    TaskState,
)
from agent.acp_requester.outbox import Outbox
from agent.acp_requester.publication import DiffStats, PublicationGate, PublishTicket
from agent.acp_requester.quota import (
    OwnerCap,
    QuotaDecision,
    assess_from_plan,
    decide_on_quota,
    is_quota_error,
)
from agent.acp_requester.session import AcpAgentSession, AdapterRegistry
from agent.acp_requester.wire import AgentExited, AgentRpcError
from agent.acp_requester.workspace import GitFailed, PatchSnapshot, SessionWorkspace

MAX_QUOTA_CONTINUES = 3
_RUN_FAILURES = (
    AgentExited,
    TimeoutError,
    OSError,
    GitFailed,
    subprocess.SubprocessError,
)
_UNAUTHENTICATED_DENIALS = frozenset(
    {
        DenyReason.UNKNOWN_FIELD,
        DenyReason.MALFORMED,
        DenyReason.NO_GRANT,
        DenyReason.BAD_SIGNATURE,
        DenyReason.SCOPE_MISMATCH,
    }
)
CONTINUE_PROMPT = "Continue the task from the current state of the workspace."


class UsageMeter(Protocol):
    def spent_units(self, task_id: str) -> float: ...


Publisher = Callable[[PublishTicket, bytes], None]


@dataclass
class TaskRun:
    task_id: str
    authorized: AuthorizedOffer
    workspace: SessionWorkspace
    state: TaskState = TaskState.AWAITING_CONSENT
    pause_reason: PauseReason | None = None
    session: AcpAgentSession | None = None
    quota_continues: int = 0
    interrupt: str | None = None
    lock: threading.RLock = field(default_factory=threading.RLock)

    @property
    def grant_id(self) -> str:
        return self.authorized.grant.grant_id


class RequesterBridge:
    def __init__(
        self,
        *,
        authorizer: OfferAuthorizer,
        store: GrantStore,
        prompt: ConsentPrompt,
        outbox: Outbox,
        gate: PublicationGate,
        confinement: Confinement,
        registry: AdapterRegistry,
        checkouts: Mapping[RepoId, Path],
        workspace_root: Path,
        is_online: Callable[[], bool],
        clock: Clock,
        network: NetworkPolicy = NetworkPolicy.NONE,
        owner_cap: OwnerCap | None = None,
        usage: UsageMeter | None = None,
        accept_unpinned_egress: bool = False,
    ) -> None:
        if network is NetworkPolicy.HTTPS_ONLY and not accept_unpinned_egress:
            raise ValueError(
                "HTTPS_ONLY cannot pin hosts; the caller must accept unpinned egress"
            )
        self._authorizer = authorizer
        self._store = store
        self._prompt = prompt
        self._outbox = outbox
        self._gate = gate
        self._confinement = confinement
        self._registry = registry
        self._checkouts = dict(checkouts)
        self._root = workspace_root
        self._is_online = is_online
        self._clock = clock
        self._network = network
        self._cap = owner_cap
        self._usage = usage
        self._runs: dict[str, TaskRun] = {}
        self._lock = threading.Lock()

    def handle_offer(self, raw: Mapping[str, Any]) -> TaskRun:
        try:
            authorized = self._authorizer.authorize(raw)
            offer = authorized.offer
            if not self._is_online():
                raise BridgeDenied(DenyReason.OFFLINE)
            self._registry.launch_for(offer.agent)
            checkout = self._checkouts.get(offer.scope.repo)
            if checkout is None:
                raise BridgeDenied(DenyReason.SCOPE_MISMATCH, "no local checkout bound")
            obtain_task_consent(self._prompt, authorized)
            workspace = SessionWorkspace.create(
                checkout, offer.base_ref, self._root, offer.offer_id
            )
        except BridgeDenied as denied:
            self._report_denied(raw, denied)
            raise
        run = TaskRun(offer.offer_id, authorized, workspace)
        self._move(run, TaskState.RUNNING)
        with self._lock:
            self._runs[run.task_id] = run
        self._outbox.append(
            run.task_id,
            EventKind.TASK_STARTED,
            {"offer_id": offer.offer_id, "agent": offer.agent.value},
        )
        return run

    def run(self, run: TaskRun) -> TaskState:
        with run.lock:
            if run.state in (TaskState.READY_FOR_REVIEW, TaskState.APPROVED):
                self._move(run, TaskState.RUNNING)
            if run.state is not TaskState.RUNNING:
                raise BridgeDenied(DenyReason.MALFORMED, "task is not runnable")
            try:
                self._require_live(run)
                if run.session is None:
                    self._start_session(run)
                self._drive(run, run.authorized.offer.prompt)
            except BridgeDenied as denied:
                self._on_denied(run, denied)
            except _RUN_FAILURES as exc:
                self._fail(run, type(exc).__name__)
            return run.state

    def resume(self, run: TaskRun) -> TaskState:
        with run.lock:
            if run.state is not TaskState.PAUSED:
                raise BridgeDenied(DenyReason.MALFORMED, "task is not paused")
            self._move(run, TaskState.RUNNING)
            try:
                self._require_live(run)
                self._close_session(run)
                self._start_session(run)
                self._drive(run, CONTINUE_PROMPT)
            except BridgeDenied as denied:
                self._on_denied(run, denied)
            except _RUN_FAILURES as exc:
                self._fail(run, type(exc).__name__)
            return run.state

    def connection_lost(self, run: TaskRun) -> None:
        self._interrupt(run, "offline")

    def cancel(self, run: TaskRun) -> None:
        self._interrupt(run, "cancelled")

    def revoke(self, grant_id: str) -> None:
        try:
            self._store.revoke(grant_id, self._clock())
        finally:
            with self._lock:
                affected = [r for r in self._runs.values() if r.grant_id == grant_id]
            for run in affected:
                self._interrupt(run, "revoked")

    def _interrupt(self, run: TaskRun, why: str) -> None:
        # run() holds run.lock while blocked on the agent, so the stop must be signalled before
        # waiting for the lock, or a hung agent could never be cancelled.
        run.interrupt = why
        session = run.session
        if session is not None:
            session.cancel()
        with run.lock:
            self._settle(run)

    def _settle(self, run: TaskRun) -> None:
        why, run.interrupt = run.interrupt, None
        if why is None or run.state in TERMINAL_STATES:
            return
        if why == "offline" and run.state is not TaskState.RUNNING:
            return
        self._stop_with_checkpoint(run, why)
        if why == "offline":
            self._move(run, TaskState.PAUSED, pause=PauseReason.OFFLINE)
            return
        self._move(run, TaskState.REVOKED if why == "revoked" else TaskState.CANCELLED)
        self._cleanup(run)

    def request_review(self, run: TaskRun) -> None:
        with run.lock:
            if run.state not in (TaskState.READY_FOR_REVIEW, TaskState.APPROVED):
                raise BridgeDenied(DenyReason.MALFORMED, "task is not ready for review")
            snap = run.workspace.snapshot()
            self._gate.request_approval(
                run.task_id,
                run.grant_id,
                snap.patch,
                snap.base_sha,
                DiffStats(snap.files, snap.insertions, snap.deletions),
            )
            if run.state is TaskState.READY_FOR_REVIEW:
                self._move(run, TaskState.APPROVED)

    def publish(self, run: TaskRun, publisher: Publisher) -> None:
        with run.lock:
            if run.state is not TaskState.APPROVED:
                raise BridgeDenied(DenyReason.APPROVAL_MISSING)
            snap = run.workspace.snapshot()
            try:
                ticket = self._gate.authorize_publish(
                    run.task_id, run.grant_id, snap.patch
                )
            except BridgeDenied as denied:
                if denied.reason is DenyReason.REVOKED:
                    self._stop_with_checkpoint(run, "revoked")
                    self._move(run, TaskState.REVOKED)
                    self._cleanup(run)
                elif denied.reason is DenyReason.APPROVAL_INVALIDATED:
                    self._move(run, TaskState.READY_FOR_REVIEW)
                self._report_denied({"offer_id": run.task_id}, denied)
                raise
            publisher(ticket, snap.patch)
            self._move(run, TaskState.PUBLISHED)
            self._cleanup(run)

    def _drive(self, run: TaskRun, text: str) -> None:
        session = run.session
        assert session is not None
        if run.interrupt is not None:
            self._settle(run)
            return
        try:
            stop = session.prompt(text)
        except AgentRpcError as error:
            if not is_quota_error(error.code, error.message, error.data):
                self._fail(run, "agent_error")
                return
            self._on_quota(run, session)
            return
        except AgentExited:
            if run.interrupt is not None:
                self._settle(run)
                return
            self._checkpoint(run, "agent-exited")
            raise
        if stop == "cancelled":
            if run.interrupt is not None:
                self._settle(run)
            else:
                self._checkpoint(run, "cancelled")
                self._move(run, TaskState.CANCELLED)
                self._cleanup(run)
            return
        snap = self._checkpoint(run, "final")
        self._close_session(run)
        self._move(run, TaskState.READY_FOR_REVIEW)
        self._outbox.append(
            run.task_id,
            EventKind.DIFF_READY,
            {
                "patch_sha256": snap.sha256,
                "files": snap.files,
                "insertions": snap.insertions,
                "deletions": snap.deletions,
            },
        )

    def _on_quota(self, run: TaskRun, session: AcpAgentSession) -> None:
        self._checkpoint(run, "quota")
        decision = QuotaDecision.WAIT
        if self._usage is not None and run.quota_continues < MAX_QUOTA_CONTINUES:
            entries = [{"status": e.status} for e in session.plan]
            assessment = assess_from_plan(entries, self._usage.spent_units(run.task_id))
            decision = decide_on_quota(assessment, self._cap)
        self._outbox.append(
            run.task_id, EventKind.QUOTA_PAUSED, {"decision": decision.value}
        )
        if decision is QuotaDecision.CONTINUE:
            run.quota_continues += 1
            self._drive(run, CONTINUE_PROMPT)
            return
        self._close_session(run)
        self._move(run, TaskState.PAUSED, pause=PauseReason.QUOTA)

    def _start_session(self, run: TaskRun) -> None:
        launch = self._registry.launch_for(run.authorized.offer.agent)
        session = AcpAgentSession(
            launch, run.workspace, self._confinement, self._network
        )
        session.start()
        run.session = session

    def _require_live(self, run: TaskRun) -> None:
        grant = self._store.get(run.grant_id)
        if grant is None or not grant.active:
            raise BridgeDenied(DenyReason.REVOKED)
        if not self._is_online():
            raise BridgeDenied(DenyReason.OFFLINE)

    def _on_denied(self, run: TaskRun, denied: BridgeDenied) -> None:
        self._report_denied({"offer_id": run.task_id}, denied)
        if run.state in TERMINAL_STATES:
            return
        if denied.reason is DenyReason.REVOKED:
            self._stop_with_checkpoint(run, "revoked")
            self._move(run, TaskState.REVOKED)
            self._cleanup(run)
        elif denied.reason is DenyReason.OFFLINE:
            self._stop_with_checkpoint(run, "offline")
            self._move(run, TaskState.PAUSED, pause=PauseReason.OFFLINE)
        elif denied.reason in (
            DenyReason.UNSUPPORTED_AGENT,
            DenyReason.UNSUPPORTED_PROTOCOL,
        ):
            self._stop_with_checkpoint(run, "unsupported")
            self._move(run, TaskState.PAUSED, pause=PauseReason.UNSUPPORTED)
        else:
            self._fail(run, denied.reason.value)

    def _fail(self, run: TaskRun, code: str) -> None:
        if run.state in TERMINAL_STATES:
            return
        with contextlib.suppress(GitFailed, subprocess.SubprocessError, OSError):
            self._stop_with_checkpoint(run, "failed")
        self._close_session(run)
        self._outbox.append(run.task_id, EventKind.FAILED, {"code": code})
        self._move(run, TaskState.FAILED)
        self._cleanup(run)

    def _stop_with_checkpoint(self, run: TaskRun, label: str) -> None:
        session = run.session
        if session is not None:
            session.cancel()
        self._close_session(run)
        self._checkpoint(run, label)

    def _checkpoint(self, run: TaskRun, label: str) -> PatchSnapshot:
        snap = run.workspace.snapshot()
        run.workspace.checkpoint(label)
        self._outbox.append(
            run.task_id,
            EventKind.CHECKPOINT_SAVED,
            {"patch_sha256": snap.sha256, "files": snap.files},
        )
        return snap

    def _close_session(self, run: TaskRun) -> None:
        if run.session is not None:
            run.session.close()
            run.session = None

    def _cleanup(self, run: TaskRun) -> None:
        self._close_session(run)
        run.workspace.cleanup()

    def _move(
        self, run: TaskRun, state: TaskState, *, pause: PauseReason | None = None
    ) -> None:
        if state not in TRANSITIONS.get(run.state, frozenset()):
            raise BridgeDenied(
                DenyReason.MALFORMED, f"{run.state.value} -> {state.value}"
            )
        run.state = state
        run.pause_reason = pause if state is TaskState.PAUSED else None
        data: dict[str, str] = {"state": state.value}
        if run.pause_reason is not None:
            data["reason"] = run.pause_reason.value
        self._outbox.append(run.task_id, EventKind.STATE_CHANGED, data)

    def _report_denied(self, raw: Mapping[str, Any], denied: BridgeDenied) -> None:
        if denied.reason in _UNAUTHENTICATED_DENIALS:
            return
        task_id = raw.get("offer_id") if isinstance(raw, Mapping) else None
        if isinstance(task_id, str) and 0 < len(task_id) <= 128:
            self._outbox.append(
                task_id, EventKind.DENIED, {"reason": denied.reason.value}
            )

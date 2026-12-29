"""Dispatch-owned approval transport; never extends a completed turn's stream lifetime.

A background child takes a lease at dispatch (``agent.subagents.background``). Its prompts go through the
``background_notify`` the gateway turn runner published for the chat
(``gateway/run_turn_runner_approval_transport.py``), before and after the parent turn ends, so ending
the parent never withdraws or strands them (#133514). A surface that publishes none keeps main's
behaviour while a turn runs and fails closed once none does, instead of parking an approval nobody can
see.
"""
from contextvars import ContextVar
from weakref import WeakSet

_current = ContextVar("approval_notify_lease", default=None)
_leases = WeakSet()  # Guarded by approval._lock; does not keep completed workers alive.


_JOB_SCOPE = "\x00job:"


class NotifyLease:
    def __init__(self, session_key, callback, parent=None):
        self.session_key = session_key
        self.callback = callback
        self.active = True
        self._parent = parent
        self._scope = session_key

    @property
    def scope(self):
        """Whose standing permissions apply: the chat's, or one job's once its turn left the chat. A child
        dispatched by that turn follows it."""
        return self._scope if self._parent is None else self._parent.scope

    def enter_job(self, job_id):
        self._scope = f"{self.session_key}{_JOB_SCOPE}{job_id}"
        return self._scope

    def _target_locked(self):
        """The lease's own transport. A surface that published none (CLI, TUI, ACP) keeps main's
        behaviour: the session's notifier while one is registered, else nothing (fail closed).

        The lease transport is used even while the dispatching turn still runs: that turn's notifier
        projects onto its canonical execution generation, which can settle mid-send. A child prompt
        must outlive the parent, so it never borrows the parent's generation, typing or stream."""
        from approval import gate as approval
        if not self.active:
            return None
        return self.callback or approval._gateway_notify_cbs.get(self.session_key)

    def deliverable(self):
        """False only while the lease is live but nothing could show its prompt."""
        from approval import gate as approval
        with approval._lock:
            return not self.active or self._target_locked() is not None

    def notify(self, data):
        from approval import gate as approval
        with approval._lock:
            target = self._target_locked()
        if target is None:
            raise RuntimeError("Approval notification unavailable: background task ended or transport missing")
        target(data)

    def release(self):
        from approval import gate as approval
        with approval._lock:
            self.active = False
            self.callback = None
            _leases.discard(self)
            queue = approval._gateway_queues.get(self.session_key, [])
            for entry in list(queue):
                if entry.owner is self:
                    queue.remove(entry)
                    entry.cancelled = "background task ended"
                    entry.event.set()
            if not queue:
                approval._gateway_queues.pop(self.session_key, None)


def acquire(session_key, turn_callback=None):
    """The lease of a dispatched child; with *turn_callback*, of the gateway turn that shows its prompts through it."""
    from approval import gate as approval
    with approval._lock:
        # Only a transport built to outlive its turn is kept; a turn-scoped callback is not.
        lease = NotifyLease(session_key, turn_callback, parent=None) if turn_callback is not None else NotifyLease(
            session_key, getattr(approval._gateway_notify_cbs.get(session_key), "background_notify", None),
            parent=current(session_key))
        _leases.add(lease)
        return lease


def scope(session_key):
    """The key under which *session_key*'s standing permissions are kept for the turn that asks."""
    lease = current(session_key)
    return session_key if lease is None else lease.scope


def in_session(scope_key, session_key):
    return scope_key == session_key or scope_key.startswith(f"{session_key}{_JOB_SCOPE}")


def revoke_session_locked(session_key):
    """Called by clear_session under approval._lock before waking pending waits."""
    for lease in list(_leases):
        if lease.session_key == session_key:
            lease.active = False
            lease.callback = None
            _leases.discard(lease)


def stranded_denial(session_key, is_gateway, noun, pattern_key, description):
    """The fail-closed result for a background child's request no chat can show (its dispatching
    turn ended and its surface left it no transport), else None. ``pending_approval`` there would be
    a prompt nobody can see or ``/approve``."""
    lease = current(session_key)
    if not is_gateway or lease is None or lease.deliverable():
        return None
    from approval.gate import _denied
    return _denied(
        "BLOCKED: no approval channel is available to ask the user — the gateway turn "
        f"that delivers approval prompts has ended, so this {noun} did not run "
        "and no prompt can be answered from this context. Do NOT retry or rephrase; "
        "run it from an interactive turn instead.",
        pattern_key=pattern_key, description=description, outcome="notify_failed", noun=noun)


def current(session_key):
    lease = _current.get()
    return lease if lease is not None and lease.session_key == session_key else None


def moved(lease):
    """Whether *lease* belongs to a turn that left its chat."""
    return lease is not None and lease.scope != lease.session_key


def enter(lease):
    return _current.set(lease)


def leave(token, lease):
    _current.reset(token)
    lease.release()


def run(lease, fn):
    token = enter(lease)
    try:
        return fn()
    finally:
        leave(token, lease)

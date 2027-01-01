"""Headless requester-side bridge: a shared-project task runs on the requester's own machine as a
local ACP v1 agent, under a revocable grant, per-task consent and review before publication.

Opt-in and unused unless a caller builds a :class:`RequesterBridge`; nothing here is wired to a
gateway, UI or the ``user_device_bridge``.

* ``models``: shared shapes (scope, offer, states, events, denial reasons).
* ``pairing`` / ``grants``: one-time pairing confirmed at both ends, the persisted revocable grant
  store, the replay ledger and the offer authorizer.
* ``consent``: the requester-local prompt protocol and per-task consent.
* ``quota``: completion assessment and the owner-cap decision.
* ``outbox``: outbound-only events with reconnect replay, and the upload consent gate.
* ``publication``: approval bound to the exact patch and recheck of repo, push target and rights.
* ``wire`` / ``confinement`` / ``workspace`` / ``workspace_fs`` / ``session``: the stdio process,
  OS confinement, the isolated per-task clone and the ACP client session.
* ``bridge``: the task lifecycle that composes all of the above.
"""

from agent.acp_requester.bridge import RequesterBridge, TaskRun, UsageMeter

__all__ = ["RequesterBridge", "TaskRun", "UsageMeter"]

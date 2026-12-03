"""Initiative: a bot notices a change, does the safe part and tells its owner in its own chat.

- ``signals``: the contract a collector speaks, ``Signal``, ``Collected`` and ``Collector``.
- ``settings``: the ``proactive.initiative`` opt-in and its source filter, read per profile.
- ``store``: cursors, pending signals, rounds and told stories, kept in the profile's ``state.db``.
- ``plan``: the pure decision to wait, drop or start a turn for the pending signals.
- ``notice``: the one message the turn rides on, with untrusted text fenced as data.
- ``turns``: the Bot Chat port that admits the turn and reads its outcome.
- ``delivery``: the reach policy verdicts and the push after the bot spoke.
- ``engine``: one pass per profile, collect then drive the round in flight or start one.
- ``runtime``: ``schedule_pass``, the off-loop entry the cron ticker calls per served profile.
- ``collectors``: the name to collector table.
"""

from __future__ import annotations

from gateway.initiative.runtime import schedule_pass
from gateway.initiative.signals import Collected, Collector, Signal

__all__ = ["Collected", "Collector", "Signal", "schedule_pass"]

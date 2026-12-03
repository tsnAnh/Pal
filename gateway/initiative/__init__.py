"""Initiative: a bot that notices a change, does the safe part and tells its owner in its own chat.

- ``signals``: the contract a collector speaks, ``Signal``, ``Collected`` and ``Collector``.
"""

from __future__ import annotations

from gateway.initiative.signals import Collected, Collector, Signal

__all__ = ["Collected", "Collector", "Signal"]

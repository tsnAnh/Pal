"""Idle-CPU benchmark for the messaging gateway: seeds N profiles in a temp HERMES_HOME, boots the real
``hermes gateway run``, and reports CPU, memory, per-thread time and sampled stack shares over a quiet window.

- ``cli``: the orchestrator (``python -m scripts.gateway_idle_bench``).
- ``seed``: runs under the gateway's interpreter and builds the profiles and state.db contents.
- ``child``: the gateway entry that installs the in-process observer before ``hermes_cli.main``.
- ``observer``: per-thread CPU and busy-stack sampler living inside the gateway process (bench only).
- ``report``: window arithmetic, stack aggregation and run statistics.
"""

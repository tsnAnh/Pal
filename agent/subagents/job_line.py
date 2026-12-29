"""Whether one more background job may start: the bot's running-job limit and the machine's free memory."""

from __future__ import annotations

import psutil

DEFAULT_MAX_RUNNING_JOBS = 10
_MB = 1024 * 1024
# One `claude -p` call of the directsdk provider: 209 MB in the largest process tree measured (Linux, 150k tokens of
# history) and 5 MB in Hermes. The reserve covers what was not measured: the tools a job runs, and macOS.
JOB_MEMORY_BYTES = 220 * _MB
KEEP_FREE_BYTES = 2048 * _MB
# A job this young has not reached its full size yet, so free memory does not show it.
GROWING_SECONDS = 60.0


def _available_memory() -> int:
    return psutil.virtual_memory().available


def memory_allows(*, subagents: int, growing: int) -> bool:
    """Whether *subagents* more fit in free memory next to the *growing* ones that just started."""
    return _available_memory() - (growing + subagents) * JOB_MEMORY_BYTES >= KEEP_FREE_BYTES


def may_start(*, running: int, limit: int, subagents: int, growing: int) -> bool:
    """*running* counts one bot's jobs; *growing* counts young subagents of every bot, which share the machine.
    A bot with nothing running always starts one job, or a small machine would never move its line."""
    if running == 0:
        return True
    return running < limit and memory_allows(subagents=subagents, growing=growing)

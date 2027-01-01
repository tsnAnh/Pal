from __future__ import annotations

from typing import Any

DISK_DEFAULTS: dict[str, Any] = {
    "worktree_min_free_gb": 2,  # no new worktree unless its disk keeps this many GB + 2x the checkout free; 0 = off
    # Stale git worktree lifecycle: the sweep (at `hermes -w` startup, every 6h from the cron ticker, in
    # every repo Hermes made a worktree in) removes clean merged trees idle past their tier (hermes-*/
    # subagent-* 24h, named 72h) and archives dirty or unpushed ones to refs/hermes/archive/<tree> first
    # (`hermes worktree restore <name>`). Live and Kanban t_<hex> trees are never touched.
    "worktrees": {
        "archive_dirty": True,  # false = never remove a dirty/unpushed tree (the pre-archive behaviour)
        # Untracked files larger than this (MB) are not archived, so a tree holding one is kept.
        "archive_max_file_mb": 50,
        # The sweep deletes archive refs older than this many days. 0 keeps them forever.
        "archive_retention_days": 30,
        # Optional size budget (GB) for idle trees: past it the oldest idle trees are archived and
        # removed first. Live, young and Kanban trees are never counted or touched. 0 = off.
        "max_total_gb": 0,
        "install_state_retention_days": 14,  # installs/<key> of a missing checkout, unused this long, goes; 0 = never
    },
    "storage": {
        "mode": "protect",
        "budget_gb": None,
        "free_floor_gb": None,
        "bot_limit_gb": None,
        "bot_limits_gb": {},
        "snapshot_days": 14,
        "browser_task_days": 14,
        "temp_days": 14,
        "external_cleanup": [],
    },
}

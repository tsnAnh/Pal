from __future__ import annotations

import logging
import os
import shutil
import sys
from pathlib import Path

from storage.holders import Holders
from storage.measure import reclaimable
from storage.registry import StorageClass, class_paths

logger = logging.getLogger(__name__)

_COMMAND_SECONDS = 900
_KNOWN_LOCATIONS = {"kiri": ".kiri/bin/kiri", "pnpm": ".local/bin/pnpm"}


def _unused_tools(root: Path) -> list[Path]:
    from pm.cli import _live_pin
    from pm.lock import Facts, Lockfile
    from pm.paths import lockfile_path
    from pm.store import Store

    store = Store(root / "tools")
    if not (store.root / "facts.json").is_file():
        return []
    facts = Facts(store.root / "facts.json", strict=True)
    live = _live_pin(store, Lockfile(lockfile_path()))
    used = {row["entry"] for name in facts.names() for row in facts.variants(name) if live(name, row)}
    return [entry for entry in sorted(store.root.iterdir())
            if entry.is_dir() and not entry.is_symlink() and not entry.name.startswith(".") and entry.name not in used]


def shared_candidates(row: StorageClass, root: Path, holders: Holders) -> list[tuple[Path, int | None, str]]:
    try:
        paths = _unused_tools(root) if row.key == "pinned_tools" else class_paths(row, root)
    except (OSError, ValueError):
        logger.warning("Could not read which shared tools are in use", exc_info=True)
        return [(root / "tools", None, "could not check whether it is in use")]
    reason = "an older version that nothing uses" if row.key == "pinned_tools" else "downloads again when needed"
    found: list[tuple[Path, int | None, str]] = []
    for path in paths:
        if blocked := holders.blocks(path):
            return [(path, None, blocked)]
        size = reclaimable(path)
        found.append((path, size.bytes, reason) if size.complete else (path, None, "could not be measured"))
    return found


def _run(argv: list[str], env: dict[str, str]) -> str:
    from hermes_cli._subprocess_compat import bounded_probe_run

    done = bounded_probe_run(argv, timeout=_COMMAND_SECONDS, env=env, owned=True)
    if done is None:
        return "did not finish"
    return "ok" if done.returncode == 0 else f"exit {done.returncode}"


def _tool(name: str) -> tuple[str | None, dict[str, str]]:
    from pm.packages import pnpm_env, uv_cache_path
    from pm import env_for

    env = env_for(name)
    env = pnpm_env(env) if name == "pnpm" else {**env, "UV_CACHE_DIR": str(uv_cache_path())}
    return shutil.which(name, path=env.get("PATH")), env


def clean_shared(key: str, root: Path) -> None:
    if key == "pinned_tools":
        outcomes = [_run([sys.executable, "-m", "hermes_cli.main", "pm", "gc"], {**os.environ, "HERMES_HOME": str(root)})]
    else:
        outcomes = []
        for name, arguments in (("uv", ("cache", "prune")), ("pnpm", ("store", "prune"))):
            binary, env = _tool(name)
            if binary is not None:
                outcomes.append(_run([binary, *arguments], env))
    if failed := [outcome for outcome in outcomes if outcome != "ok"]:
        raise RuntimeError(", ".join(failed))


def run_official(command: tuple[str, ...]) -> str:
    binary = shutil.which(command[0])
    if binary is None and command[0] in _KNOWN_LOCATIONS:
        known = Path.home() / _KNOWN_LOCATIONS[command[0]]
        binary = str(known) if known.is_file() else None
    if binary is None:
        return "not installed"
    return _run([binary, *command[1:]], dict(os.environ))

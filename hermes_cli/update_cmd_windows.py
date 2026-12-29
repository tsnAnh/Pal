"""Gateway pause/resume protocol and process classifiers shared by ``hermes update`` and its callers.

The file name and the ``windows``-named functions are a cross-version contract: a running old updater
imports them from the new tree. Names are re-imported into ``update_cmd.py`` so
``hermes_cli.update_cmd.<name>`` still resolves/monkeypatches.
Origin helpers are imported lazily per function (no cycle; test patches on the origin stay effective).
"""

import logging
from contextlib import nullcontext, redirect_stdout, suppress
import os
import re
import shlex
import sys
from datetime import datetime, UTC
from pathlib import Path

from agent.deadline import poll_until
from hermes_cli.update_cmd_common import _best_effort

logger = logging.getLogger("hermes_cli.update_cmd")  # log-record parity with the origin module

_BACKEND_PURPOSES = ("serve", "dashboard")


def _try_call(fn, log_message: str, *log_args, default=None):
    """``fn()``, or *default* after logging the exception at debug (``log_message`` gets ``*log_args, exc``)."""
    try:
        return fn()
    except Exception as exc:
        logger.debug(log_message, *log_args, exc)
        return default


def _planned_stop_marker_path(profile_path: Path) -> Path:
    return Path(profile_path) / ".gateway-planned-stop.json"


def _write_update_planned_stop_marker(profile_path: Path, pid: int, *, start_time: int | None = None) -> bool:
    """Write a planned-stop marker into a specific profile home."""
    try:
        from gateway.status import _get_process_start_time
        from utils import atomic_json_write
        atomic_json_write(
            _planned_stop_marker_path(profile_path),
            {"target_pid": pid, "target_start_time": start_time if start_time is not None else _get_process_start_time(pid),
             "stopper_pid": os.getpid(), "written_at": datetime.now(UTC).isoformat()},
            indent=None, separators=(",", ":"),
        )
        return True
    except (OSError, PermissionError):
        return False


def _wait_for_windows_update_gateway_exit(pids: list[int], *, timeout: float) -> set[int]:
    """Wait for the given gateway PIDs to exit, returning survivors."""
    if not pids:
        return set()
    from gateway.status import _pid_exists

    def _alive(pid: int) -> bool:
        try:
            return bool(_pid_exists(pid))
        except Exception:
            return False

    remaining = set(pids)

    def _all_gone() -> bool:
        nonlocal remaining
        remaining = {pid for pid in remaining if _alive(pid)}
        return not remaining

    poll_until(_all_gone, max(timeout, 0.0), 0.25)
    return {pid for pid in remaining if _alive(pid)}


_HOLDER_VALUE_FLAGS_FALLBACK = frozenset({
    "--profile", "-p", "--config", "--model", "-m", "--provider", "--reasoning", "--toolsets", "-t",
    "--skills", "-s", "--continue", "-c", "--resume", "-r", "--oneshot", "-z", "--in", "--usage-file", "--cpu-profile",
})
_holder_value_flags_cache: frozenset | None = None


def _holder_value_flags() -> frozenset:
    """Top-level CLI flags that consume a value, from the REAL parser (nargs != 0); cached per process.

    Derived so the holder classifier can't drift from argparse (a handwritten subset misparsed ``--reasoning high
    serve``). Pre-argparse profile selectors are added explicitly (stripped before argparse sees argv). Falls back
    to a static snapshot when the parser can't import — the updater must classify holders even on a broken tree.

    Introspects ``build_top_level_parser()`` (every option with nargs != 0) so the holder classifier can
    never drift from the argparse surface (#91869 review: a handwritten subset misparsed ``--reasoning high
    serve`` as subcommand ``high`` and ``-m dashboard serve`` as ``dashboard`` — recreating the wrong-hint
    class).
    """
    global _holder_value_flags_cache
    if _holder_value_flags_cache is not None:
        return _holder_value_flags_cache
    flags: set[str] = {"--profile", "-p", "--config"}
    try:
        from hermes_cli._parser import build_top_level_parser
        for action in build_top_level_parser()[0]._actions:
            if action.option_strings and action.nargs != 0:
                flags.update(action.option_strings)
        _holder_value_flags_cache = frozenset(flags)
    except Exception:
        _holder_value_flags_cache = _HOLDER_VALUE_FLAGS_FALLBACK
    return _holder_value_flags_cache


def _hermes_holder_subcommand(cmdline: str) -> str | None:
    """The actual Hermes SUBCOMMAND a venv-holder argv runs, or None (callers must NOT guess a label).

    Token-based, never substring (``kanban --preserve-cache`` contains "serve"): find the ``hermes_cli.main`` /
    ``hermes(.exe)`` entry token, return the first following token that isn't a flag or a flag's value.

    Profile selectors (``--profile X``, ``-p X``) are skipped like the canonical gateway matcher does. See
    #90778.
    """
    try:
        tokens = shlex.split(cmdline, posix=False)
    except Exception:
        tokens = cmdline.split()
    # ``python -c <src> … -m hermes_cli.main <subcommand>``: the entry token belongs to the argv the
    # inline source carries for a LATER spawn, not to this holder (#107002) -- unless the source is a
    # Hermes bootstrap running the entry point in this process (#124318).
    from gateway.status_inline_source import command_line_runs_inline_source, inline_bootstrap_argv
    normalized = [t.strip("\"'").replace("\\", "/") for t in tokens]
    if command_line_runs_inline_source(normalized):
        tokens = inline_bootstrap_argv(normalized)
        if tokens is None:
            return None

    def _is_entry(i: int, token: str) -> bool:
        low = token.lower().strip("\"'").replace("\\", "/")
        return (low.endswith("hermes_cli.main") and i > 0 and tokens[i - 1] == "-m") or (
            low.rsplit("/", 1)[-1] in ("hermes", "hermes.exe")) or low.endswith("hermes_cli/main.py")

    entry_idx = next((i for i, token in enumerate(tokens) if _is_entry(i, token)), None)
    if entry_idx is None:
        return None
    value_flags = _holder_value_flags()
    i = entry_idx + 1
    while i < len(tokens):
        token = tokens[i]
        if token in value_flags or token.split("=", 1)[0] in value_flags:
            i += 1 if "=" in token else 2  # --flag value consumes two tokens; --flag=value one.
        elif token.startswith("-"):
            i += 1
        else:
            # ``dashboard password`` sets the sign-in and exits: never a dashboard server to scan, stop or reap.
            if token.lower() == "dashboard" and tokens[i + 1:i + 2] and tokens[i + 1].lower() == "password":
                return "dashboard-password"
            return token.lower()
    return None


def _venv_launcher_ancestors(pids: list[int]) -> list[int]:
    """Kept for old updaters: there are no venv launcher ancestors to report."""
    return []


def _refuse_gateway_ancestor_tree_kill(pids: list[int], *, gateway_mode: bool) -> bool:
    """Refuse a plain update that would tree-kill its own ancestry (a chat agent's ``hermes update`` is
    a gateway child; ``taskkill /T /F`` kills the updater first). ``--gateway`` is exempt (detached delivery).
    Refuse only when a nominated gateway is positively an ancestor; unknown ancestry keeps existing recovery."""
    if gateway_mode or not pids:
        return False
    def _ancestors():
        from hermes_cli.gateway import _is_pid_ancestor_of_current_process
        return [int(pid) for pid in pids if _is_pid_ancestor_of_current_process(int(pid))]

    ancestors = _try_call(_ancestors, "Could not inspect gateway ancestry before tree-kill: %s")
    if not ancestors:
        return False
    print(
        "✗ Refusing to stop the gateway process tree because this updater "
        f"is running inside it (gateway PID(s): {', '.join(str(pid) for pid in ancestors)}).\n"
        "  On Windows, taskkill /T would terminate the updater before the update can run.\n"
        "  From a chat platform, use `/update` instead.\n  Otherwise, run `hermes update` from a separate terminal."
    )
    return True


def _desktop_owns_gateway_lifecycle() -> bool:
    """True when the spawn ledger shows a Desktop-spawned control plane whose supervisor is still alive.

    See #76129, #92091.
    """
    with _best_effort('Desktop-lifecycle ledger probe failed: %s'):
        from hermes_cli.process_identity import ledger_entries, spawner_is_dead
        if any(e.get("purpose") in _BACKEND_PURPOSES and spawner_is_dead(e) is False for e in ledger_entries()):
            return True
    return False


def _pause_windows_gateways_for_update() -> dict | None:
    """Kept for old updaters: nothing to pause here (``update_cmd_posix_pause`` owns the pause)."""
    return None


def _cold_start_windows_gateway_after_update(token: dict | None = None) -> bool:
    """Kept for old updaters: there is no gateway to cold-start."""
    return True


def _refresh_windows_gateway_launchers() -> None:
    """Kept for old updaters: there are no launcher scripts to regenerate."""


def _refresh_bootstrap_cache_scripts(branch: str = "main") -> None:
    """Overwrite ``$HERMES_HOME/bootstrap-cache/install-<ref>.sh`` for *branch* from the fresh checkout.

    Old installer builds never re-download a cached branch-ref script, so a stale one runs months-old code
    forever. Guards mirror ``install_script.rs``: only the sanitized *branch* key is rewritten; commit-SHA
    pins (7-40 hex) are immutable and skipped. Best-effort: never fails the update. See #67193.
    """
    from hermes_cli.update_cmd import _m
    with _best_effort('Could not refresh bootstrap-cache scripts after update: %s'):
        cache_dir = Path(_m().get_hermes_home()) / "bootstrap-cache"
        if not cache_dir.is_dir():
            return
        safe_ref = re.sub(r"[^A-Za-z0-9._-]", "_", str(branch or "main"))  # install_script.rs::sanitize_ref()
        if re.fullmatch(r"[0-9a-fA-F]{7,40}", safe_ref):  # install_script.rs::is_valid_commit(): immutable pin
            return
        src = _m().PROJECT_ROOT / "scripts" / "install.sh"
        cached = cache_dir / f"install-{safe_ref}.sh"
        if not src.is_file() or not cached.is_file():
            return  # this ref was never bootstrap-cached — nothing to heal
        data = src.read_bytes()
        if cached.read_bytes() == data:
            return
        tmp = cached.with_suffix(cached.suffix + ".tmp")
        tmp.write_bytes(data)
        os.replace(tmp, cached)
        print(f"  ✓ Refreshed installer bootstrap-cache script(s): {cached.name}")


def _resume_windows_gateways_after_update(token: dict | None) -> None:
    """Restart the gateways previously paused for update."""
    if not token or not token.get("resume_needed"):
        return
    # The foreground call sites register this same function via atexit as a safety net for
    # process death before they get a chance to run it themselves (#115563). Once execution
    # actually reaches here — foreground or the atexit fallback itself — ownership is taken:
    # unregister immediately so a failure below (or the foreground caller failing after this
    # returns) cannot replay the same RuntimeError a second time at interpreter teardown.
    # ``unregister`` is a no-op when this function was never registered.
    import atexit
    atexit.unregister(_resume_windows_gateways_after_update)
    if token.get("platform") != "posix":
        token["resume_needed"] = False
        return
    # Startup recovery runs ahead of an unrelated command whose stdout may be parsed (``--json``):
    # its notices go to stderr, as ``recover()``'s own do.
    with redirect_stdout(sys.stderr) if token.get("recovery") else nullcontext():
        _resume_unless_torn(token)


def _resume_unless_torn(token: dict) -> None:
    """Resume the paused set, or leave it owed when the checkout is not whole."""
    from hermes_cli import update_pause_record as pause_record
    if token.get("pause_id"):
        whole, why = pause_record.tree_is_whole(token)
        if not whole:
            # Starting gateways now would boot them on a half-written tree, or on the previous
            # dependencies while a sync that has not failed yet is still owed (once it failed they
            # start on that generation, see _deps_hold_resume). The durable record keeps the
            # obligation for the next launch, which runs after the interrupted-pull restore and
            # the dependency sync.
            print(f"  ⚠ Paused gateway(s) left stopped: {why}.\n"
                  "    The next `hermes` command (or `hermes update`) restarts them.")
            if kept := token.get("kept_isolated_owners"):  # never stopped, and not in the durable record
                from hermes_cli.update_cmd_posix_pause import _report_unswitched_isolated_listeners
                _report_unswitched_isolated_listeners(token, kept, reason=why)
            token["resume_needed"] = False
            token["resume_deferred"] = why
            pause_record.sync(token)
            return
    if pause_record.runs_on_previous_dependencies():
        # Before the resume: a partial failure raises, and the gateways it did start still need this.
        print("  ⚠ The dependency sync for this code failed: a paused gateway that starts now may run on the previous dependencies.\n"
              "    Run `hermes update` again to finish it, then `hermes gateway restart` to load them.")
    try:
        _resume_paused_set(token)
    finally:
        pause_record.sync(token)


def _resume_paused_set(token: dict) -> None:
    """Bring every paused runtime back (Linux/macOS pre-swap pause, ``update_cmd_posix_pause``)."""
    from hermes_cli.update_cmd_posix_pause import resume_paused_set
    return resume_paused_set(token)


def _resume_windows_gateways_and_merge_outcome(outcome, _windows_gateway_resume, gateway_mode: bool):
    """Resume gateways paused for the update and fold the token into ``outcome``'s systemd/launchd-style
    bookkeeping so reconciliation never reports a healthy gateway as unaccounted. Must never abort the update."""
    from hermes_cli.update_cmd import _m
    try:
        _m()._resume_windows_gateways_after_update(_windows_gateway_resume)
    except Exception as _windows_resume_exc:
        # Owed restart, not a failed update (C3): verification records the ``gateway_restart``
        # follow-up; the gateway's /update marker keeps the committed result.
        outcome.incomplete = True
        outcome.phase_errors.append(str(_windows_resume_exc))
        print(f"  ⚠ Windows gateway service restart incomplete: {_windows_resume_exc}")
    if not isinstance(_windows_gateway_resume, dict):
        return

    def _extend_unique(target: list, items) -> None:
        target.extend(item for item in dict.fromkeys(items) if item not in target)

    token = _windows_gateway_resume
    # Failed relaunches are absent from the token so they still surface. Best-effort.
    with _best_effort('Could not merge Windows relaunch outcome into fleet reconciliation bookkeeping: %s'):
        _extend_unique(outcome.relaunched_profiles, token.get("relaunched_profiles") or [])
    windows_restarted = list(token.get("restarted_services") or [])
    service_profiles = token.get("service_profiles") or {}
    _extend_unique(outcome.restarted_services, windows_restarted)
    _extend_unique(outcome.relaunched_profiles, (p for p in (service_profiles.get(n) for n in windows_restarted) if p))
    _extend_unique(outcome.failed_or_stale_units, (str(service_profiles.get(n) or n) for n in (token.get("services") or [])))
    with suppress(Exception):
        from hermes_cli.update_receipt import record_gateway_restart
        record_gateway_restart(
            restarted_services=outcome.restarted_services, relaunched_profiles=outcome.relaunched_profiles,
            externally_supervised_profiles=outcome.externally_supervised_profiles, killed_pids=sorted(outcome.killed_pids),
            failed_units=outcome.failed_or_stale_units, incomplete=outcome.incomplete or bool(outcome.failed_or_stale_units),
            phase_error="; ".join(outcome.phase_errors) or None,
        )

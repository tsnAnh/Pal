"""Retired Windows gateway names requested by already-running historical updaters."""
from __future__ import annotations

from pathlib import Path
from typing import NoReturn

from hermes_cli._old_updater import stop_historical_updater


def get_task_name() -> NoReturn:
    stop_historical_updater("hermes_cli.gateway_windows.get_task_name")


def is_installed() -> NoReturn:
    stop_historical_updater("hermes_cli.gateway_windows.is_installed")


def is_task_registered() -> NoReturn:
    stop_historical_updater("hermes_cli.gateway_windows.is_task_registered")


def reconcile_scheduled_task(task_name: str) -> NoReturn:
    stop_historical_updater("hermes_cli.gateway_windows.reconcile_scheduled_task")


def reconcile_autostart_launchers() -> NoReturn:
    stop_historical_updater("hermes_cli.gateway_windows.reconcile_autostart_launchers")


def _write_task_script() -> NoReturn:
    stop_historical_updater("hermes_cli.gateway_windows._write_task_script")


def windowless_gateway_restart_spec(run_argv: list[str], home: str | None = None) -> NoReturn:
    stop_historical_updater("hermes_cli.gateway_windows.windowless_gateway_restart_spec")


def _spawn_detached(script_path: Path | None = None, home: Path | None = None) -> NoReturn:
    stop_historical_updater("hermes_cli.gateway_windows._spawn_detached")


def _live_gateway_pids(all_profiles: bool = False, home: Path | None = None, pid_filter=None) -> NoReturn:
    stop_historical_updater("hermes_cli.gateway_windows._live_gateway_pids")


def _wait_for_gateway_ready(timeout_s: float = 6.0, interval_s: float = 0.4, confirm_s: float = 2.0, all_profiles: bool = False,
                            home: Path | None = None, pid_filter=None) -> NoReturn:
    stop_historical_updater("hermes_cli.gateway_windows._wait_for_gateway_ready")


def _write_start_attestation(pids: list[int], via: str, home: Path | None = None) -> NoReturn:
    stop_historical_updater("hermes_cli.gateway_windows._write_start_attestation")


def _consume_start_attestation(generation: str, home: Path | None = None) -> NoReturn:
    stop_historical_updater("hermes_cli.gateway_windows._consume_start_attestation")


def attested_death_generation(current_pids: list[int], home: Path | None = None) -> NoReturn:
    stop_historical_updater("hermes_cli.gateway_windows.attested_death_generation")


def _report_gateway_start(via: str) -> NoReturn:
    stop_historical_updater("hermes_cli.gateway_windows._report_gateway_start")


def registered_task_launchers() -> list[str]:
    return []


def _stdin_console_mode_ok() -> bool | None:
    return None


def _stdin_is_interactive(*, isatty: bool, console_mode_ok: bool | None) -> bool:
    return isatty

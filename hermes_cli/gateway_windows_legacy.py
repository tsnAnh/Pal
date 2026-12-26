"""Retired Windows launcher names requested by already-running historical updaters."""
from __future__ import annotations

from typing import NoReturn

from hermes_cli._old_updater import stop_historical_updater


def legacy_launcher_artifacts() -> NoReturn:
    stop_historical_updater("hermes_cli.gateway_windows_legacy.legacy_launcher_artifacts")


def warn_legacy_launchers() -> NoReturn:
    stop_historical_updater("hermes_cli.gateway_windows_legacy.warn_legacy_launchers")


def remove_legacy_launchers() -> NoReturn:
    stop_historical_updater("hermes_cli.gateway_windows_legacy.remove_legacy_launchers")

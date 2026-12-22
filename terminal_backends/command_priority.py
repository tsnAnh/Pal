from __future__ import annotations

import sys

from agent.runtime_session_store import is_worker_process
from gateway import systemd_scope
from hermes_platform.resolver import locate_command

_GIVE_WAY_BY = "10"


def give_way_to_gateway(argv: list[str]) -> list[str]:
    if sys.platform == "win32" or not (systemd_scope._is_supervised_gateway_process() or is_worker_process()):
        return argv
    nice = locate_command("nice").command
    return [*nice, "-n", _GIVE_WAY_BY, *argv] if nice else argv

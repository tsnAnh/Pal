from __future__ import annotations

import shutil
import sys

from agent.runtime_session_store import is_worker_process
from gateway import systemd_scope

_GIVE_WAY_BY = "10"


def give_way_to_gateway(argv: list[str]) -> list[str]:
    if sys.platform == "win32" or not (systemd_scope._is_supervised_gateway_process() or is_worker_process()):
        return argv
    nice = shutil.which("nice")
    return [nice, "-n", _GIVE_WAY_BY, *argv] if nice else argv

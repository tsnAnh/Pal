from __future__ import annotations

import os
import re

import pytest

from gateway import systemd_scope
from terminal_backends.local import LocalEnvironment
from terminal_backends.process_registry import ProcessRegistry

pytestmark = pytest.mark.platforms("posix")

_REPORT_AND_EXIT = 'echo "nice=$(ps -o ni= -p $$ | tr -d " ")"; exit 7'


@pytest.fixture(params=[True, False], ids=["gateway", "other-host"])
def in_gateway(request, monkeypatch):
    monkeypatch.setattr(systemd_scope, "_is_supervised_gateway_process", lambda: request.param)
    return request.param


def _yields(output: str) -> bool:
    return int(re.search(r"nice=(-?\d+)", output).group(1)) > os.getpriority(os.PRIO_PROCESS, 0)


def test_foreground_command_gives_way_only_to_a_gateway(in_gateway, tmp_path):
    env = LocalEnvironment(cwd=str(tmp_path), timeout=30)
    try:
        result = env.execute(_REPORT_AND_EXIT)
    finally:
        env.cleanup()
    assert result["returncode"] == 7
    assert _yields(result["output"]) is in_gateway


@pytest.mark.parametrize("use_pty", [False, True], ids=["pipe", "pty"])
def test_background_command_gives_way_only_to_a_gateway(in_gateway, tmp_path, use_pty):
    registry = ProcessRegistry()
    session = registry.spawn_local(_REPORT_AND_EXIT, cwd=str(tmp_path), use_pty=use_pty)
    result = registry.wait(session.id, timeout=30)
    assert result["exit_code"] == 7
    assert _yields(result["output"]) is in_gateway

from __future__ import annotations

import os
from pathlib import Path

from scripts.gateway_idle_bench.observer import Observer

CONTROL_FD_ENV = "GATEWAY_IDLE_BENCH_CONTROL_FD"
OUT_DIR_ENV = "GATEWAY_IDLE_BENCH_OUT_DIR"
STACK_HZ_ENV = "GATEWAY_IDLE_BENCH_STACK_HZ"
SITECUSTOMIZE_SOURCE = "from scripts.gateway_idle_bench.child import install\n\ninstall()\n"


def install() -> None:
    fd = os.environ.pop(CONTROL_FD_ENV, None)
    if fd is None:
        return
    Observer(
        control_fd=int(fd),
        out_dir=Path(os.environ.pop(OUT_DIR_ENV)),
        stack_hz=float(os.environ.pop(STACK_HZ_ENV)),
        repo_root=str(Path(__file__).resolve().parents[2]),
    ).start()

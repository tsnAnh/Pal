"""What the dashboard's ``/api/pty`` chat still imports now that the Ink TUI is gone.

``_make_tui_argv`` refuses with the reason (``/api/pty`` reports a ``SystemExit`` to the browser);
``_apply_tui_python_env`` pins the child's Hermes tree and interpreter.
"""

import os
import sys
from pathlib import Path
from typing import Optional


def _make_tui_argv(tui_dir: Path, tui_dev: bool, notices: Optional[list] = None) -> tuple[list[str], Path]:
    print("Error: the terminal UI is no longer part of Hermes. Run `hermes` for the classic CLI.",
          file=sys.stderr)
    sys.exit(1)


def _safe_tui_cwd(env: Optional[dict] = None) -> str:
    from hermes_cli.main import PROJECT_ROOT
    try:
        return os.getcwd()
    except FileNotFoundError:
        candidate = ((env or {}).get("PWD") or os.environ.get("PWD") or "").strip()
        if candidate and Path(candidate).is_dir():
            return candidate
        return str(PROJECT_ROOT)


def _apply_tui_python_env(env: dict) -> None:
    """Pin the child's Python helpers to this process's tree and interpreter; repair its cwd."""
    from hermes_cli.main import PROJECT_ROOT
    env["HERMES_PYTHON_SRC_ROOT"] = str(PROJECT_ROOT)
    env["HERMES_PYTHON"] = sys.executable

    cwd = str(env.get("HERMES_CWD") or "").strip()
    if not cwd or not Path(cwd).is_dir():
        env["HERMES_CWD"] = _safe_tui_cwd(env)

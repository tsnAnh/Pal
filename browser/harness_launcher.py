"""The interpreter browser_exec runs the harness in: it installs Hermes's screenshot and tab helpers, then runs
``browser_harness.run``. :func:`run` is the harness process ``harness_command`` (``tools/browser_use_shot.py``)
starts for one call.

This file runs in the harness interpreter, which has no Hermes checkout on sys.path, so it imports nothing from
Hermes. :func:`bootstrap` loads it by absolute path and compiles it from its source: no sys.path lookup (a module in
the cwd cannot stand in for it) and no cached bytecode. Hermes imports it only to call :func:`bootstrap`.
"""

from __future__ import annotations

import importlib.machinery
import importlib.util
import os
import runpy

_HELPERS_MODULE = "browser_harness_agent_helpers"  # the name browser_harness.helpers imports agent_helpers.py as


def bootstrap(entry: str, *args: object) -> str:
    """``python -c`` source that loads this file and calls ``entry(*args)``. The arguments are literals in that
    source, so they are fixed before anything the workspace holds is read or run."""
    path = os.path.abspath(__file__)
    return (
        "import importlib.util\n"
        f"spec = importlib.util.spec_from_file_location('hermes_browser_harness_launcher', {path!r})\n"
        "launcher = importlib.util.module_from_spec(spec)\n"
        "with open(spec.origin, 'rb') as source:\n"
        "    exec(compile(source.read(), spec.origin, 'exec', dont_inherit=True), launcher.__dict__)\n"
        f"launcher.{entry}(*{args!r})\n"
    )


def run(shot_path: str, activate: str) -> None:
    """The harness process of one browser_exec call. ``activate`` is an ``ACTIVATE_*`` mode of the screenshot
    module at ``shot_path``."""
    _helpers_from_source()
    spec = importlib.util.spec_from_file_location("hermes_browser_use_shot", shot_path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load the screenshot helpers from {shot_path}")
    shot = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(shot)
    import browser_harness.helpers
    shot.install(browser_harness.helpers, activate=activate)
    runpy.run_module("browser_harness.run", run_name="__main__", alter_sys=True)


def _helpers_from_source() -> None:
    """The workspace agent_helpers.py runs from its source, the text the code guard checked, never from a .pyc
    planted beside it."""
    get_code = importlib.machinery.SourceFileLoader.get_code

    def helpers_get_code(self, fullname):
        if fullname != _HELPERS_MODULE:
            return get_code(self, fullname)
        return compile(self.get_data(self.path), self.path, "exec", dont_inherit=True)
    importlib.machinery.SourceFileLoader.get_code = helpers_get_code

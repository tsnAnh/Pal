"""One live owner pick on a turn a background result opened runs the exact prepared call once.

Failure cases first: another option, changed arguments, changed terms behind the same preview, a pick carried into the
next completion, a typed message instead of a pick, a viewer that may answer but not approve, a replayed answer and a
lost reply must each run nothing more."""
from pathlib import Path
import subprocess
import sys

from tests.fixtures.child_env import hermes_child_env


def test_a_live_pick_on_a_completion_turn_runs_the_prepared_call_once(tmp_path):
    home, state = tmp_path / "home", tmp_path / "state"
    home.mkdir()
    state.mkdir(mode=0o700)
    repo = Path(__file__).resolve().parents[2]
    env = hermes_child_env(("PATH", "LANG", "TZ"))
    env.update(HOME=str(home), USERPROFILE=str(home), HERMES_HOME=str(state), PYTHONPATH=str(repo))
    result = subprocess.run(
        [sys.executable, str(Path(__file__).parent / "fixtures" / "owner_pick_completion_peer.py")],
        cwd=tmp_path, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=240, check=False)
    assert result.returncode == 0, result.stdout[-4000:] + result.stderr[-6000:]
    assert (state / "passed").read_text() == "one live pick, one call"

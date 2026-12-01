import os
from pathlib import Path
import subprocess
import sys


def test_clarify_without_a_live_owner_chat_is_queued_and_answered_later(tmp_path):
    root = Path(__file__).resolve().parents[2]
    env = {k: os.environ[k] for k in ('PATH', 'LANG', 'TZ', 'TIRITH_ENABLED') if k in os.environ}
    env['PYTHONPATH'] = str(root)
    proc = subprocess.run([sys.executable, str(root / 'tests/gateway/fixtures/clarify_queue_peer.py'),
                           str(tmp_path)], cwd=root, env=env, stdin=subprocess.DEVNULL,
                          capture_output=True, text=True, timeout=280, check=False)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    print(proc.stdout)


def test_the_sweep_enters_only_the_profiles_that_have_queued_questions(tmp_path, monkeypatch):
    import asyncio
    from contextlib import nullcontext
    from types import SimpleNamespace

    from gateway import clarify_queue

    def authority(name):
        return SimpleNamespace(persistence=SimpleNamespace(scope=SimpleNamespace(profile_dir=tmp_path / name)))

    quiet, waiting = authority("quiet"), authority("waiting")
    (tmp_path / "quiet").mkdir()
    (tmp_path / "waiting" / "runtime" / "clarify_queue").mkdir(parents=True)
    runner = SimpleNamespace(_running=True, session_authority=None,
                             session_authorities=SimpleNamespace(serving=lambda: [quiet, waiting]))
    entered, swept = [], []

    async def sweep(candidate, now):
        swept.append(candidate)
        runner._running = False

    monkeypatch.setattr(clarify_queue, "SWEEP_SECONDS", 0)
    monkeypatch.setattr(clarify_queue, "sweep", sweep)
    monkeypatch.setattr(clarify_queue, "owner_scope", lambda candidate: entered.append(candidate) or nullcontext())

    asyncio.run(clarify_queue.run_watcher(runner))

    assert entered == [waiting] and swept == [waiting]

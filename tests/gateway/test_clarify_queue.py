"""A clarify nobody can answer live waits in the owner's Bot Chat; the answer returns as a later turn."""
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

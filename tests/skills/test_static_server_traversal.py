"""The optional-skill static file server must refuse path traversal.

`scrollcraft/scripts/serve.mjs` compared with a bare `startsWith(ROOT)`, so a
sibling directory sharing the root's name prefix passed. It is exercised here
over a raw socket (the Node HTTP client would normalise `..` away).
"""
from __future__ import annotations

import shutil
import socket
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest

from tests.waiting import wait_until
from tests.loopback_ports import listen_port as _free_port

REPO = Path(__file__).resolve().parents[2]
SERVE = REPO / "optional-skills/web-development/scrollcraft/scripts/serve.mjs"

# The servers are Node scripts; on a runner without node the Popen below raises
# FileNotFoundError instead of failing a test. Skip rather than red the job.
pytestmark = pytest.mark.skipif(
    shutil.which("node") is None, reason="node is required to run the static servers"
)


@contextmanager
def _serving(argv: list[str], cwd: Path, port: int) -> Iterator[None]:
    """Run a server for the block; the wait for its port sits inside the cleanup."""
    log = cwd / "server.log"
    with log.open("w", encoding="utf-8") as out:
        proc = subprocess.Popen(["node", *argv], cwd=str(cwd), stdout=out, stderr=subprocess.STDOUT)
    try:
        wait_until(lambda: _listening(proc, port, log), timeout=20, what=f"server listening on {port}")
        yield
    finally:
        proc.terminate()
        proc.wait(timeout=10)


def _listening(proc: subprocess.Popen, port: int, log: Path) -> bool:
    if proc.poll() is not None:
        raise AssertionError(f"server exited {proc.returncode}: {log.read_text(encoding='utf-8')}")
    try:
        socket.create_connection(("127.0.0.1", port), timeout=1).close()
    except OSError:
        return False
    return True


def _raw_get(port: int, target: str) -> str:
    with socket.create_connection(("127.0.0.1", port), timeout=10) as sock:
        sock.sendall(
            f"GET {target} HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n".encode()
        )
        data = b""
        while True:
            chunk = sock.recv(4096)
            if not chunk:
                break
            data += chunk
    return data.decode("utf-8", "replace")


def _status(response: str) -> int:
    return int(response.split(" ", 2)[1])


def test_scrollcraft_serve_refuses_sibling_prefix_escape(tmp_path):
    root = tmp_path / "app"
    root.mkdir()
    (root / "index.html").write_text("INDEX", encoding="utf-8")
    (root / "style.css").write_text("body{}", encoding="utf-8")
    sibling = tmp_path / "app-secret"
    sibling.mkdir()
    (sibling / "secret.txt").write_text("TOPSECRET", encoding="utf-8")

    port = _free_port()
    with _serving([str(SERVE), "--root", str(root), "--port", str(port)], tmp_path, port):
        traversal = _raw_get(port, "/../app-secret/secret.txt")
        malformed = _raw_get(port, "/%E0%A4%A")
        root_index = _raw_get(port, "/")
        style = _raw_get(port, "/style.css")

    assert "TOPSECRET" not in traversal, traversal
    assert _status(traversal) == 403, traversal
    # A malformed escape is answered, and the server is still up for the next request.
    assert _status(malformed) == 400, malformed
    assert _status(root_index) == 200 and "INDEX" in root_index, root_index
    assert _status(style) == 200 and "body{}" in style, style


@pytest.mark.platforms("posix")  # requests a POSIX absolute path under `/`
def test_scrollcraft_serve_with_filesystem_root_serves_files(tmp_path):
    """`--root /` must still serve ordinary files, not refuse every path."""
    target = tmp_path / "page.html"
    target.write_text("ROOTSERVED", encoding="utf-8")

    port = _free_port()
    with _serving([str(SERVE), "--root", "/", "--port", str(port)], tmp_path, port):
        response = _raw_get(port, target.as_posix())

    assert _status(response) == 200 and "ROOTSERVED" in response, response

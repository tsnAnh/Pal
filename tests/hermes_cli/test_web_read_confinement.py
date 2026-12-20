"""Locked preview and review routes share the managed-file read boundary."""


import pytest
from starlette.testclient import TestClient

from hermes_cli import web_server


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(web_server.app.state, "auth_required", False, raising=False)
    with TestClient(web_server.app) as client:
        client.headers[web_server._SESSION_HEADER_NAME] = web_server._SESSION_TOKEN
        yield client


@pytest.mark.parametrize("locked", [True, False])
def test_preview_respects_locked_root_and_sensitive_paths(client, monkeypatch, tmp_path, locked):
    root = tmp_path / "root"
    root.mkdir()
    if locked:
        monkeypatch.setenv("HERMES_DASHBOARD_FILES_ROOT", str(root))
    else:
        monkeypatch.delenv("HERMES_DASHBOARD_FILES_ROOT", raising=False)
    safe = root / "safe.txt"
    secret = root / "auth.json"
    outside = tmp_path / "outside.txt"
    for path in (safe, secret, outside):
        path.write_text("example", encoding="utf-8")
    for endpoint in ("read-text", "read-data-url", "download"):
        for path in (safe, secret, outside):
            response = client.get(f"/api/fs/{endpoint}", params={"path": str(path)})
            denied = path == secret or (locked and path == outside)
            assert response.status_code == (403 if denied else 200)
    response = client.get("/api/fs/list", params={"path": str(root)})
    names = {entry["name"] for entry in response.json()["entries"]}
    assert "safe.txt" in names
    assert "auth.json" not in names
    assert client.get("/api/fs/list", params={"path": str(tmp_path)}).status_code == (403 if locked else 200)



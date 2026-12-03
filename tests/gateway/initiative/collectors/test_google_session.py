from __future__ import annotations

import json
from types import SimpleNamespace

from google.auth.transport import requests as google_requests

from gateway.initiative.collectors._google import TOKEN_FILE, authorized_session
from gateway.initiative.collectors._support import CLI_TIMEOUT_SECONDS


def test_an_expired_sign_in_is_refreshed_with_a_bounded_wait_and_the_token_file_stays_as_it_was(tmp_path, monkeypatch):
    stored = json.dumps({"token": "old", "refresh_token": "r", "client_id": "c", "client_secret": "s",
                         "token_uri": "https://oauth2.googleapis.com/token", "expiry": "2020-01-01T00:00:00Z"})
    (tmp_path / TOKEN_FILE).write_text(stored, encoding="utf-8")
    waits = []

    def answer(self, url, method="GET", body=None, headers=None, timeout=None, **kwargs):
        waits.append(timeout)
        return SimpleNamespace(status=200, headers={}, data=b'{"access_token": "new", "expires_in": 3600}')

    monkeypatch.setattr(google_requests.Request, "__call__", answer)

    session = authorized_session(tmp_path)

    assert session.credentials.token == "new"
    assert waits == [CLI_TIMEOUT_SECONDS]
    assert (tmp_path / TOKEN_FILE).read_text(encoding="utf-8") == stored

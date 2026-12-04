from __future__ import annotations

import functools
import importlib.util
import json
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import requests

from gateway.initiative.collectors._support import CLI_TIMEOUT_SECONDS, CollectorError, CollectorUnavailable, Deadline

TOKEN_FILE = "google_token.json"
_AUTH = "https://www.googleapis.com/auth/"
GMAIL_SCOPES = (_AUTH + "gmail.readonly", _AUTH + "gmail.modify", "https://mail.google.com/")
CALENDAR_SCOPES = tuple(_AUTH + name for name in ("calendar", "calendar.readonly", "calendar.events", "calendar.events.readonly"))

SessionFactory = Callable[[Path], Any]


def token_grants(home: Path, scopes: tuple[str, ...]) -> bool:
    if importlib.util.find_spec("google.auth") is None or importlib.util.find_spec("requests") is None:
        return False
    try:
        payload = json.loads((Path(home) / TOKEN_FILE).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return False
    if not isinstance(payload, dict) or not (payload.get("refresh_token") or payload.get("token")):
        return False
    granted = payload.get("scopes") or payload.get("scope")
    if isinstance(granted, str):
        granted = granted.split()
    if not isinstance(granted, list) or not granted:
        return True
    return bool(set(scopes) & {str(item) for item in granted})


# the token file is read, never rewritten: the google-workspace skill owns that file
def authorized_session(home: Path) -> Any:
    from google.auth.exceptions import GoogleAuthError
    from google.auth.transport.requests import AuthorizedSession, Request
    from google.oauth2.credentials import Credentials

    try:
        creds = Credentials.from_authorized_user_file(str(Path(home) / TOKEN_FILE))
        if creds.refresh_token and (creds.expired or not creds.token):
            creds.refresh(functools.partial(Request(), timeout=CLI_TIMEOUT_SECONDS))
    except (OSError, ValueError, GoogleAuthError):
        raise CollectorUnavailable("google sign-in is no longer valid") from None
    return AuthorizedSession(creds)


class GoogleApi:

    def __init__(self, home: Path, deadline: Deadline, session_factory: SessionFactory = authorized_session) -> None:
        self._home = Path(home)
        self._deadline = deadline
        self._factory = session_factory
        self._session: Any = None

    def remaining(self) -> float:
        return self._deadline.remaining()

    def get(self, url: str, params: Mapping[str, Any] | None = None, *, missing: Any = ...) -> Any:
        timeout = min(CLI_TIMEOUT_SECONDS, self._deadline.remaining())
        if timeout <= 0:
            raise CollectorUnavailable("pass time budget spent")
        if self._session is None:
            self._session = self._factory(self._home)
        from google.auth.exceptions import GoogleAuthError
        try:
            response = self._session.get(url, params=dict(params or {}), timeout=timeout)
        except (requests.RequestException, GoogleAuthError):
            raise CollectorUnavailable("google did not answer") from None
        status = response.status_code
        if status in (404, 410) and missing is not ...:
            return missing
        if status in (401, 403):
            raise CollectorUnavailable(f"google refused the request (status {status})")
        if status == 429 or status >= 500:
            raise CollectorUnavailable(f"google is limiting or failing (status {status})")
        if status >= 400:
            raise CollectorError(f"google rejected the request (status {status})")
        try:
            return response.json()
        except ValueError:
            raise CollectorError("google sent an unreadable answer") from None

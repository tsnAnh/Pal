from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

NOW = 1_800_000_000.0


class Response:
    def __init__(self, status: int = 200, body: Any = None) -> None:
        self.status_code = status
        self._body = body

    def json(self) -> Any:
        if self._body is ValueError:
            raise ValueError("not json")
        return self._body


class Session:

    def __init__(self, routes: dict[str, Any]) -> None:
        self.routes = routes
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def get(self, url: str, params: dict[str, Any] | None = None, timeout: float | None = None) -> Response:
        self.calls.append((url, dict(params or {})))
        for suffix, answer in self.routes.items():
            if suffix in url:
                result = answer(url, params or {}) if callable(answer) else answer
                return result if isinstance(result, Response) else Response(200, result)
        return Response(404, {})

    def paths(self) -> list[str]:
        return [url.split("/v1/users/me")[-1] for url, _ in self.calls]


def session_factory(session: Session) -> Callable[[Path], Session]:
    return lambda home: session


def write_google_token(home: Path, scopes: list[str] | None) -> None:
    payload: dict[str, Any] = {"refresh_token": "r", "token": "t"}
    if scopes is not None:
        payload["scopes"] = scopes
    (home / "google_token.json").write_text(json.dumps(payload), encoding="utf-8")

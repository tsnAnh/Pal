from __future__ import annotations

import json
import shutil
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from gateway.initiative.collectors._support import CliRunner, CollectorError, CollectorUnavailable, Deadline, child_env, run_cli

API_ROOT = "https://api.github.com"
LOG_TAIL_BYTES = 64 * 1024
_LOGIN_KEYS = ("GH_TOKEN", "GITHUB_TOKEN", "GH_CONFIG_DIR")


class GithubRefused(CollectorUnavailable):
    pass


class GithubForbidden(CollectorUnavailable):
    pass


class GithubRateLimited(CollectorUnavailable):
    pass


@dataclass(frozen=True, slots=True)
class Reply:
    status: int
    headers: Mapping[str, str]
    body: Any


def gh_env(home: Path) -> dict[str, str]:
    return child_env(home, _LOGIN_KEYS, pin_gh_config=True)


def gh_ready(home: Path) -> bool:
    env = gh_env(home)
    if shutil.which("gh", path=env.get("PATH")) is None:
        return False
    if env.keys() & {"GH_TOKEN", "GITHUB_TOKEN"}:
        return True
    config = env.get("GH_CONFIG_DIR") or str(Path(env.get("XDG_CONFIG_HOME") or Path(env.get("HOME", "~")).expanduser() / ".config") / "gh")
    return (Path(config) / "hosts.yml").is_file()


def api_path(url: str) -> str | None:
    return url.removeprefix(API_ROOT) if url.startswith(f"{API_ROOT}/repos/") else None


class Gh:
    def __init__(self, env: Mapping[str, str], deadline: Deadline, runner: CliRunner = run_cli) -> None:
        self._env = env
        self._deadline = deadline
        self._run = runner

    def get(self, path: str, *, etag: str | None = None, missing: bool = False) -> Reply:
        argv = ["gh", "api", "-i", "--hostname", "github.com", path]
        if etag:
            argv += ["-H", f"If-None-Match: {etag}"]
        raw = self._run(argv, env=self._env, deadline=self._deadline, max_bytes=1024 * 1024, ok_codes=(0, 1))
        head, _, body = raw.decode("utf-8", "replace").replace("\r\n", "\n").partition("\n\n")
        lines = head.split("\n")
        try:
            status = int(lines[0].split()[1])
        except (IndexError, ValueError):
            raise CollectorError("gh answered without a status") from None
        headers = {k.strip().lower(): v.strip() for k, _, v in (line.partition(":") for line in lines[1:])}
        if status == 404 and missing:
            return Reply(404, headers, None)
        if not (200 <= status < 300 or status == 304):
            raise _refusal(status, headers, body)
        if status == 304 or not body.strip():
            return Reply(status, headers, None)
        try:
            return Reply(status, headers, json.loads(body))
        except ValueError:
            raise CollectorError("gh sent an unreadable answer") from None

    def job_log_tail(self, repo: str, job_id: int) -> str:
        raw = self._run(["gh", "api", "--hostname", "github.com", f"/repos/{repo}/actions/jobs/{job_id}/logs"], env=self._env,
                        deadline=self._deadline, max_bytes=LOG_TAIL_BYTES, keep_tail=True)
        return raw.decode("utf-8", "replace")


def _refusal(status: int, headers: Mapping[str, str], body: str) -> CollectorError:
    limited = headers.get("x-ratelimit-remaining") == "0" or "retry-after" in headers or "rate limit" in body.lower()
    if status == 429 or (status == 403 and limited):
        return GithubRateLimited(f"github rate limit reached (status {status})")
    if status in (401, 403):
        return (GithubRefused if status == 401 else GithubForbidden)(f"github refused the login (status {status})")
    return CollectorError(f"github answered status {status}")

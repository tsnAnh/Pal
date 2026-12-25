from __future__ import annotations

import base64
import json
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from .retry import StepFailed, twice

BUNDLE_ID = "dev.tsnanh.pal"
API = "https://api.appstoreconnect.apple.com/v1"
SCRIPT = Path(__file__).resolve().parents[2] / "apps/apple/Scripts/testflight"
EXIT_UPLOAD = 4
POLL_SECONDS = 60
UPLOAD_TIMEOUT_SECONDS = 35 * 60
PROCESSING_TIMEOUT_SECONDS = 40 * 60
RENUMBER_SECONDS = 61
INSTALLABLE = frozenset({"READY_FOR_BETA_TESTING", "IN_BETA_TESTING"})
BLOCKED = frozenset({"PROCESSING_EXCEPTION", "MISSING_EXPORT_COMPLIANCE", "EXPIRED"})
FAILED_PROCESSING = frozenset({"FAILED", "INVALID"})


class ProcessingTimeout(StepFailed):
    def __init__(self) -> None:
        super().__init__("processing")


class Verdict(StrEnum):
    PENDING = "pending"
    READY = "ready"
    BLOCKED = "blocked"


@dataclass(frozen=True, slots=True)
class Credentials:
    key_file: Path
    key_id: str
    issuer_id: str


def verdict(build: Mapping | None, beta: Mapping | None) -> Verdict:
    """Testers can install a build once it is processed and its internal state is ready or in testing."""
    if build is None:
        return Verdict.PENDING
    if build.get("processingState") in FAILED_PROCESSING:
        return Verdict.BLOCKED
    if build.get("processingState") != "VALID" or beta is None:
        return Verdict.PENDING
    state = beta.get("internalBuildState")
    return Verdict.READY if state in INSTALLABLE else Verdict.BLOCKED if state in BLOCKED else Verdict.PENDING


def wait_installable(check: Callable[[], Verdict], *, sleep: Callable[[float], None] = time.sleep,
                     clock: Callable[[], float] = time.monotonic, timeout: float = PROCESSING_TIMEOUT_SECONDS) -> None:
    deadline = clock() + timeout
    while (seen := check()) is Verdict.PENDING:
        if clock() >= deadline:
            raise ProcessingTimeout
        sleep(POLL_SECONDS)
    if seen is Verdict.BLOCKED:
        raise StepFailed("processing")


def release(credentials: Credentials, *, stamp: Callable[[], str],
            send: Callable[[str, Credentials], None] | None = None,
            check: Callable[[Credentials, str], Callable[[], Verdict]] | None = None,
            wait: Callable[[Callable[[], Verdict]], None] | None = None,
            pause: Callable[[float], None] = time.sleep) -> str:
    """Upload a build and wait until it can be installed; a failed step is retried once.

    A build still processing when the wait ran out is checked again, never uploaded twice. Every other failure
    uploads a new build, numbered from the next minute so it is newer than the one that failed.
    """
    send = send or (lambda number, creds: upload(number, creds))
    check = check or check_build
    wait = wait or wait_installable
    unfinished: list[str] = []

    def attempt() -> str:
        number = unfinished.pop() if unfinished else stamp()
        if number not in sent:
            send(number, credentials)
            sent.append(number)
        try:
            wait(check(credentials, number))
        except ProcessingTimeout:
            unfinished.append(number)
            raise
        return number

    sent: list[str] = []
    return twice(attempt, lambda: None if unfinished else pause(RENUMBER_SECONDS))


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _raw_signature(der: bytes) -> bytes:
    r_at, s_at = 4, 6 + der[3]
    r, s = der[r_at:r_at + der[3]], der[s_at:s_at + der[s_at - 1]]
    return r.lstrip(b"\0").rjust(32, b"\0") + s.lstrip(b"\0").rjust(32, b"\0")


def token(credentials: Credentials, now: float | None = None) -> str:
    """An ES256 token for the App Store Connect API, signed by openssl so the runner needs no Python packages."""
    issued = int(time.time() if now is None else now)
    head = _b64(json.dumps({"alg": "ES256", "kid": credentials.key_id, "typ": "JWT"}).encode())
    claims = _b64(json.dumps({"iss": credentials.issuer_id, "iat": issued, "exp": issued + 600,
                              "aud": "appstoreconnect-v1"}).encode())
    signed = subprocess.run(["openssl", "dgst", "-sha256", "-sign", str(credentials.key_file)],
                            input=f"{head}.{claims}".encode(), capture_output=True, check=True, timeout=30)
    return f"{head}.{claims}.{_b64(_raw_signature(signed.stdout))}"


def _get(credentials: Credentials, path: str, **query: str) -> dict:
    request = urllib.request.Request(f"{API}/{path}?{urllib.parse.urlencode(query)}",
                                     headers={"Authorization": f"Bearer {token(credentials)}"})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.load(response)
    except urllib.error.HTTPError as exc:
        if exc.code in {401, 403, 404}:
            raise StepFailed("processing") from exc
        return {}
    except (urllib.error.URLError, TimeoutError, ValueError):
        return {}


def check_build(credentials: Credentials, number: str) -> Callable[[], Verdict]:
    """Ask App Store Connect about build *number* of Pal; a request that fails in transit reads as not yet, never as ready."""
    def check() -> Verdict:
        app = _get(credentials, "apps", **{"filter[bundleId]": BUNDLE_ID}).get("data")
        if not app:
            return Verdict.PENDING
        found = _get(credentials, "builds", **{"filter[app]": app[0]["id"], "filter[version]": number,
                                               "include": "buildBetaDetail", "limit": "1"})
        builds, included = found.get("data") or [], found.get("included") or []
        return verdict(builds[0]["attributes"] if builds else None, included[0]["attributes"] if included else None)

    return check


def upload(number: str, credentials: Credentials | None, script: Path = SCRIPT) -> None:
    command = [str(script), "--build-number", number]
    if credentials:
        command += ["--asc-key-file", str(credentials.key_file), "--asc-key-id", credentials.key_id,
                    "--asc-issuer-id", credentials.issuer_id]
    try:
        code = subprocess.run(command, check=False, timeout=UPLOAD_TIMEOUT_SECONDS).returncode
    except subprocess.TimeoutExpired as exc:
        raise StepFailed("upload") from exc
    if code:
        raise StepFailed("upload" if code == EXIT_UPLOAD else "build")

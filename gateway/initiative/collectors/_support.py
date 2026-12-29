from __future__ import annotations

import re
import subprocess
import threading
import time
from collections import deque
from collections.abc import Callable, Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from gateway.initiative.signals import Signal

CLI_TIMEOUT_SECONDS = 10.0
PASS_BUDGET_SECONDS = 10.0
MAX_SIGNALS_PER_PASS = 20
MAX_SIGNAL_LINES = 6
EMITTED_KEYS_KEPT = 200

CliRunner = Callable[..., bytes]


class CollectorError(RuntimeError):
    pass


class CollectorUnavailable(CollectorError):
    pass


class Deadline:
    def __init__(self, seconds: float = PASS_BUDGET_SECONDS, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._end = clock() + seconds

    def remaining(self) -> float:
        return max(0.0, self._end - self._clock())


def run_cli(
    argv: Sequence[str],
    *,
    env: Mapping[str, str] | None,
    deadline: Deadline,
    max_bytes: int = 256 * 1024,
    keep_tail: bool = False,
    read_limit: int = 8 * 1024 * 1024,
    ok_codes: Iterable[int] = (0,),
) -> bytes:
    # a job log ends with its failure, so keep_tail keeps the end of what was read
    timeout = min(CLI_TIMEOUT_SECONDS, deadline.remaining())
    if timeout <= 0:
        raise CollectorUnavailable("pass time budget spent")
    name = Path(argv[0]).name
    try:
        proc = subprocess.Popen(
            list(argv), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            env=dict(env) if env is not None else None,
        )
    except OSError:
        raise CollectorUnavailable(f"{name} could not be started") from None
    timed_out = threading.Event()

    def expire() -> None:
        timed_out.set()
        proc.kill()

    timer = threading.Timer(timeout, expire)
    timer.start()
    try:
        data, cut = _read_bounded(proc.stdout, max_bytes, keep_tail, read_limit if keep_tail else max_bytes)
    finally:
        timer.cancel()
        proc.kill()
        proc.wait()
    if timed_out.is_set():
        raise CollectorUnavailable(f"{name} timed out")
    return data if cut or proc.returncode in ok_codes else _fail(name, proc.returncode)


def _fail(name: str, code: int | None) -> bytes:
    raise CollectorError(f"{name} exited with status {code}")


def _read_bounded(stream: Any, keep: int, keep_tail: bool, read_limit: int) -> tuple[bytes, bool]:
    chunks: deque[bytes] = deque()
    held = total = 0
    while total < read_limit:
        chunk = stream.read(min(65536, read_limit - total))
        if not chunk:
            break
        total += len(chunk)
        chunks.append(chunk)
        held += len(chunk)
        while keep_tail and held - len(chunks[0]) >= keep:
            held -= len(chunks.popleft())
    data = b"".join(chunks)
    return (data[-keep:] if keep_tail else data[:keep]), total >= read_limit


def child_env(home: Path, secret_keys: Iterable[str] = (), *, pin_gh_config: bool = False) -> dict[str, str]:
    # the launch profile's credentials must not reach a CLI that acts for another profile
    from agent.secret_scope import build_profile_secret_scope
    from terminal_backends.local import _is_routed_home, hermes_subprocess_env, served_profile_child_env

    env = served_profile_child_env(
        base=hermes_subprocess_env(inherit_credentials=False), target_home=str(home), inherit_credentials=False)
    scope = build_profile_secret_scope(Path(home))
    wanted = (*secret_keys, *_TRANSPORT_KEYS)
    env.update((key, scope[key]) for key in wanted if scope.get(key))
    if pin_gh_config and _is_routed_home(home) and not env.keys() & {"GH_TOKEN", "GITHUB_TOKEN", "GH_CONFIG_DIR"}:
        env["GH_CONFIG_DIR"] = str(Path(home) / "gh")
    return env


_TRANSPORT_KEYS = ("HTTPS_PROXY", "HTTP_PROXY", "ALL_PROXY", "NO_PROXY", "https_proxy", "http_proxy", "all_proxy",
                   "no_proxy", "SSL_CERT_FILE", "SSL_CERT_DIR")


def profile_config(home: Path) -> Mapping[str, Any]:
    from hermes_cli.config_effective import load_user_config_effective

    return load_user_config_effective(Path(home) / "config.yaml", want_deepcopy=False)


def proactive_setting(home: Path, *path: str, default: Any = None) -> Any:
    node: Any = profile_config(home).get("proactive")
    for part in path:
        if not isinstance(node, Mapping):
            return default
        node = node.get(part)
    return default if node is None else node


_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029\u200b-\u200f\u202a-\u202e\u2066-\u2069]+")
_URL = re.compile(r"(?i)\b(?:https?://|www\.)\S+")
_CODE_WORD = r"(?:code|otp|pin|passcode|password|token|verification|verify|2fa|one[- ]time|c[oó]digo|m[aã])"
_CODE_VALUE = r"(?=[A-Z0-9-]{4,12}\b)(?=[A-Z-]*\d)[A-Z0-9-]{4,12}|\d{3}[ -]\d{3}"
_KEYED_CODE = re.compile(rf"(?i)\b({_CODE_WORD}\b[^\n\d]{{0,30}}?)({_CODE_VALUE})")
_BARE_CODE = re.compile(r"\b\d{6,8}\b")


def one_line(text: object, limit: int) -> str:
    cleaned = " ".join(_CONTROL.sub(" ", str(text or "")).split())
    return cleaned if len(cleaned) <= limit else cleaned[: max(0, limit - 1)].rstrip() + "…"


def redact(text: str) -> str:
    text = _URL.sub("[link]", text)
    text = _KEYED_CODE.sub(lambda m: f"{m.group(1)}[code]", text)
    return _BARE_CODE.sub("[code]", text)


def safe_text(text: object, limit: int) -> str:
    return one_line(redact(one_line(text, limit * 2)), limit)


def signal_text(lines: Iterable[str]) -> str:
    return "\n".join([line for line in lines if line][:MAX_SIGNAL_LINES])


def cap_signals(signals: list[Signal], overflow: Callable[[int], Signal]) -> tuple[Signal, ...]:
    if len(signals) <= MAX_SIGNALS_PER_PASS:
        return tuple(signals)
    kept = signals[: MAX_SIGNALS_PER_PASS - 1]
    return (*kept, overflow(len(signals) - len(kept)))


def remember(emitted: Iterable[str], new: Iterable[str]) -> list[str]:
    ring = deque(emitted, maxlen=EMITTED_KEYS_KEPT)
    ring.extend(new)
    return list(ring)

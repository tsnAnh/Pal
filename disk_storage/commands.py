from __future__ import annotations

import logging
import shlex
import time
from pathlib import Path

from disk_storage.holders import tree_bytes_written
from disk_storage.ledger import BOT_LIMIT_TEXT, BUDGET_TEXT, REFUSAL_TEXT
from disk_storage.levels import Level, next_level
from disk_storage.measure import free_bytes
from disk_storage.paths import StoragePaths, bot_name_for, existing
from disk_storage.policy import GB, Policy, load_policy
from disk_storage.usage import read_usage

logger = logging.getLogger(__name__)

_INSTALLS = frozenset({"install", "i", "ci", "add", "update", "upgrade", "dlx", "sync"})
_IMAGES = frozenset({"pull", "build", "load", "import", "create", "run", "up"})
_LARGE: dict[str, frozenset[str]] = {
    "git": frozenset({"clone", "fetch", "pull", "submodule", "lfs"}),
    "gh": frozenset({"clone", "download"}),
    "npm": _INSTALLS, "pnpm": _INSTALLS, "yarn": _INSTALLS, "bun": _INSTALLS, "npx": frozenset(), "bunx": frozenset(),
    "pip": _INSTALLS, "pip3": _INSTALLS, "uv": frozenset({"sync", "pip", "add", "tool", "venv", "run"}), "uvx": frozenset(),
    "brew": _INSTALLS, "cargo": frozenset({"build", "install", "test", "run"}), "go": frozenset({"build", "install", "mod"}),
    "pod": _INSTALLS, "gem": _INSTALLS, "bundle": _INSTALLS, "docker": _IMAGES, "podman": _IMAGES, "kiri": _IMAGES,
    "xcodebuild": frozenset(), "gradle": frozenset(), "gradlew": frozenset(), "flutter": frozenset({"build", "pub", "precache", "run"}),
    "huggingface-cli": frozenset({"download"}), "hf": frozenset({"download"}), "ollama": frozenset({"pull", "run"}),
    "curl": frozenset({"-o", "-O", "--output", "--remote-name", "-LO", "-Lo"}), "wget": frozenset(), "rsync": frozenset(),
    "ffmpeg": frozenset(), "yt-dlp": frozenset(), "fallocate": frozenset(), "mkfile": frozenset(), "dd": frozenset(),
}
_BREAKS = frozenset({";", "&&", "||", "|", "&", "(", ")", "{", "}", "\n"})
_PREFIXES = frozenset({"sudo", "env", "nice", "nohup", "time", "command", "exec", "caffeinate"})
_CHECK_SECONDS = 1.0
_STOP_SHARE = 4
_MIN_WRITTEN = GB // 4


def _segments(command: str) -> list[list[str]]:
    lexer = shlex.shlex(command.replace("\n", " ; "), posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    lexer.commenters = ""
    try:
        tokens = list(lexer)
    except ValueError:
        tokens = command.split()
    segments: list[list[str]] = [[]]
    for token in tokens:
        if token in _BREAKS or set(token) <= set(";&|()"):
            segments.append([])
        else:
            segments[-1].append(token)
    return [segment for segment in segments if segment]


def is_large_work(command: str) -> bool:
    for words in _segments(command):
        while words and (Path(words[0]).name in _PREFIXES or ("=" in words[0] and not words[0].startswith("-"))):
            words = words[1:]
        if not words:
            continue
        wanted = _LARGE.get(Path(words[0]).name)
        if wanted is not None and (not wanted or wanted.intersection(words[1:])):
            return True
    return False


def _refusal(policy: Policy, paths: StoragePaths, home: Path) -> str | None:
    usage = read_usage(paths)
    if next_level(usage.level, free_bytes(existing(home)), policy.floor_bytes) is Level.CRITICAL:
        return REFUSAL_TEXT
    if policy.budget_bytes and usage.hermes_bytes > policy.budget_bytes:
        return BUDGET_TEXT
    bot = bot_name_for(paths.root, home)
    limit = policy.bot_limit(bot)
    return BOT_LIMIT_TEXT if limit and usage.bot_bytes(bot) > limit else None


def refuse_command(command: str, home: Path | None = None) -> str | None:
    from hermes_constants import get_default_hermes_root, get_hermes_home

    if not is_large_work(command):
        return None
    home = home or get_hermes_home()
    root = get_default_hermes_root(home=home)
    policy = load_policy(root)
    try:
        return _refusal(policy, StoragePaths(root), home) if policy.mode.refuses else None
    except OSError as exc:
        logger.warning("Free space could not be checked before a command: %s", exc)
        return None


class WriteWatch:
    def __init__(self, pid: int, home: Path | None = None):
        from hermes_constants import get_default_hermes_root, get_hermes_home

        self._pid = pid
        self._home = home or get_hermes_home()
        policy = load_policy(get_default_hermes_root(home=self._home))
        self._stop_at = policy.floor_bytes // _STOP_SHARE if policy.mode.refuses else 0
        self._next = 0.0

    def must_stop(self) -> bool:
        now = time.monotonic()
        if not self._stop_at or now < self._next:
            return False
        self._next = now + _CHECK_SECONDS
        try:
            return free_bytes(existing(self._home)) < self._stop_at and tree_bytes_written(self._pid) >= min(_MIN_WRITTEN, self._stop_at)
        except OSError as exc:
            logger.warning("Free space could not be checked while a command was running: %s", exc)
            return False


STOPPED_TEXT = "[Stopped: this computer was about to run out of space and this command was still writing files.]"

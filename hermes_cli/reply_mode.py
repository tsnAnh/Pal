from enum import StrEnum
from pathlib import Path
from typing import Any

from hermes_cli.profile_yaml import PROFILE_YAML, load_profile_yaml, update_profile_yaml
from hermes_cli.profiles_cache import _cached_profile_read


class ReplyMode(StrEnum):
    SHORT = "short"
    NORMAL = "normal"
    DETAILED = "detailed"


DEFAULT_REPLY_MODE = ReplyMode.SHORT
_KEY = "reply_mode"


def parse_reply_mode(raw: Any) -> ReplyMode:
    if not isinstance(raw, str):
        return DEFAULT_REPLY_MODE
    try:
        return ReplyMode(raw.strip().lower())
    except ValueError:
        return DEFAULT_REPLY_MODE


def read_reply_mode(profile_dir: Path) -> ReplyMode:
    path = Path(profile_dir) / PROFILE_YAML
    return ReplyMode(_cached_profile_read(
        path, "reply-mode", lambda: parse_reply_mode((load_profile_yaml(path) or {}).get(_KEY)).value))


def write_reply_mode(profile_dir: Path, mode: ReplyMode) -> None:
    value = ReplyMode(mode).value
    update_profile_yaml(profile_dir, lambda data: data.__setitem__(_KEY, value), overwrite_unreadable=True)

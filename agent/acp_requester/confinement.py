"""OS-level restrictions for the agent process, independent of what it speaks.

Only macOS Seatbelt is implemented. Every other platform is denied: the bridge never runs an
agent unconfined.
"""

from __future__ import annotations

import os
import shutil
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Protocol

from agent.acp_requester.models import BridgeDenied, DenyReason

SANDBOX_EXEC = "/usr/bin/sandbox-exec"
PROFILE_NAME = ".sandbox-profile.sb"


class NetworkPolicy(str, Enum):
    NONE = "none"
    HTTPS_ONLY = "https_only"


@dataclass(frozen=True)
class SandboxPolicy:
    workspace: Path
    scratch: Path
    read_allow: tuple[Path, ...] = ()
    write_allow_extra: tuple[Path, ...] = ()
    network: NetworkPolicy = NetworkPolicy.NONE


class Confinement(Protocol):
    def wrap(self, argv: Sequence[str], policy: SandboxPolicy) -> list[str]: ...


_PROLOGUE = """(version 1)
(allow default)
(deny file-read-data (subpath "/Users") (subpath "/Library/Keychains")
  (subpath "/private/var/db/mds") (subpath "/Volumes"))
(deny mach-lookup (global-name "com.apple.securityd") (global-name "com.apple.SecurityServer")
  (global-name "com.apple.secd") (global-name "com.apple.security.agent")
  (global-name "com.apple.security.keychain-cache"))
(deny file-write*)
"""
_EXTRA_HOME = '(deny file-read-data (subpath (param "HOME")))\n'

_GIT_READ_ONLY = """(deny file-write* (regex (string-append "^" (regex-quote (param "WORKSPACE")) "/(.*/)?\\\\.git(/|$)")))
"""
_NO_PUSH_TOOLS = '(deny process-exec* (regex #"/(git|git-[^/]*|gh|hub|ssh|ssh-[^/]*|scp|sftp|rsync|open|osascript|mdfind|launchctl|security|sudo|su)$"))\n'
_WRITE_DEVICES = '(literal "/dev/null") (literal "/dev/dtracehelper")'
_NETWORK = {
    NetworkPolicy.NONE: "(deny network*)\n",
    NetworkPolicy.HTTPS_ONLY: (
        "(deny network*)\n"
        '(allow network-outbound (remote tcp "*:443") (remote tcp "*:53") (remote udp "*:53")'
        ' (literal "/private/var/run/mDNSResponder"))\n'
    ),
}


class SeatbeltConfinement:
    def __init__(
        self, home: Path | None = None, executable: str = SANDBOX_EXEC
    ) -> None:
        self._home = home
        self._executable = executable

    def wrap(self, argv: Sequence[str], policy: SandboxPolicy) -> list[str]:
        reads = [
            policy.workspace,
            policy.scratch,
            *policy.read_allow,
            *policy.write_allow_extra,
        ]
        writes = [policy.workspace, policy.scratch, *policy.write_allow_extra]
        params = {
            **({"HOME": self._home} if self._home is not None else {}),
            "WORKSPACE": policy.workspace,
            "SCRATCH": policy.scratch,
            **{f"READ_{i}": path for i, path in enumerate(reads)},
            **{f"WRITE_{i}": path for i, path in enumerate(writes)},
        }
        resolved = {name: _param_value(path) for name, path in params.items()}
        profile = _profile(
            len(reads), len(writes), policy.network, self._home is not None
        )
        profile_path = _write_profile(policy.scratch, profile)
        defines = [
            arg for name, value in resolved.items() for arg in ("-D", f"{name}={value}")
        ]
        return [self._executable, "-f", str(profile_path), *defines, *argv]


def select_confinement(
    platform: str = sys.platform,
    which: Callable[[str], str | None] = shutil.which,
) -> Confinement:
    if platform == "darwin" and which(SANDBOX_EXEC):
        return SeatbeltConfinement()
    raise BridgeDenied(
        DenyReason.UNSUPPORTED_PLATFORM, f"no confinement for {platform}"
    )


def _profile(
    read_count: int, write_count: int, network: NetworkPolicy, with_home: bool
) -> str:
    reads = " ".join(f'(subpath (param "READ_{i}"))' for i in range(read_count))
    writes = " ".join(f'(subpath (param "WRITE_{i}"))' for i in range(write_count))
    return (
        _PROLOGUE
        + (_EXTRA_HOME if with_home else "")
        + f"(allow file-read-data {reads})\n"
        + f"(allow file-write* {writes} {_WRITE_DEVICES})\n"
        + '(deny file-write* (subpath (string-append (param "WORKSPACE") "/.git")))\n'
        + _GIT_READ_ONLY
        + _NO_PUSH_TOOLS
        + f"(deny process-exec* {writes})\n"
        + _NETWORK[network]
    )


def _param_value(path: Path) -> str:
    if not path.is_absolute():
        raise BridgeDenied(
            DenyReason.PATH_OUTSIDE_WORKSPACE, "sandbox paths must be absolute"
        )
    text = str(path.resolve())
    if any(ord(char) < 32 or ord(char) == 127 or char in "\"'\\" for char in text):
        raise BridgeDenied(DenyReason.MALFORMED, "sandbox path has unsafe characters")
    return text


def _write_profile(scratch: Path, profile: str) -> Path:
    path = scratch / PROFILE_NAME
    descriptor = os.open(
        path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600
    )
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        handle.write(profile)
    return path

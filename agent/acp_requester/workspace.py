"""One isolated directory per task: a detached, remote-less clone the agent edits, a scratch area,
a private HOME and local checkpoints. Nothing here reads ``os.environ``; the caller passes PATH and
every allowed variable explicitly."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from agent.acp_requester.models import BridgeDenied, DenyReason

DEFAULT_PATH = "/usr/bin:/bin:/usr/sbin:/sbin:/opt/homebrew/bin:/usr/local/bin"
GIT_TIMEOUT_SECONDS = 120.0
_TASK_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}\Z")
_LABEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}\Z")
_ENV_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")
_SHA = re.compile(r"[0-9a-f]{40}([0-9a-f]{24})?\Z")
_CREDENTIAL_NAME = re.compile(
    r"(GIT|GITHUB|GH|GITLAB|GL|BITBUCKET|GITEA|SSH)(_|\Z)", re.IGNORECASE
)
_FIXED_ENV = frozenset({"PATH", "HOME", "TMPDIR", "LANG", "LC_ALL"})


class GitFailed(RuntimeError):
    def __init__(self, action: str, stderr: str) -> None:
        super().__init__(f"git {action} failed: {stderr.strip()[-300:]}")


@dataclass(frozen=True)
class PatchSnapshot:
    patch: bytes
    sha256: str
    base_sha: str
    files: int
    insertions: int
    deletions: int


class SessionWorkspace:
    def __init__(
        self, root: Path, task_id: str, base_sha: str, path_env: str = DEFAULT_PATH
    ) -> None:
        self.root = root.resolve()
        self.task_dir = _task_dir(self.root, task_id)
        self.base_sha = base_sha
        self._path_env = path_env
        self._git = shutil.which("git", path=path_env)
        if self._git is None:
            raise GitFailed("lookup", "git not found on the configured PATH")

    @property
    def work(self) -> Path:
        return self.task_dir / "work"

    @property
    def scratch(self) -> Path:
        return self.task_dir / "scratch"

    @property
    def home(self) -> Path:
        return self.task_dir / "home"

    @property
    def checkpoints(self) -> Path:
        return self.task_dir / "checkpoints"

    @property
    def _empty_hooks(self) -> Path:
        return self.task_dir / "hooks"

    @classmethod
    def create(
        cls,
        checkout: Path,
        base_ref: str,
        root: Path,
        task_id: str,
        path_env: str = DEFAULT_PATH,
    ) -> SessionWorkspace:
        task_dir = _task_dir(root.resolve(), task_id)
        if task_dir.exists() or task_dir.is_symlink():
            raise BridgeDenied(DenyReason.MALFORMED, "task directory already exists")
        workspace = cls(root, task_id, "", path_env)
        task_dir.mkdir(parents=True, mode=0o700)
        try:
            for directory in (
                workspace.scratch,
                workspace.home,
                workspace.checkpoints,
                workspace._empty_hooks,
            ):
                directory.mkdir(mode=0o700)
            workspace.base_sha = workspace._resolve_ref(checkout, base_ref)
            workspace._clone(checkout)
        except BaseException:
            workspace.cleanup(remove_checkpoints=True)
            raise
        return workspace

    def snapshot(self) -> PatchSnapshot:
        self._run("add", "-A", cwd=self.work)
        base = ("--no-renames", "--no-ext-diff", "--no-textconv", self.base_sha)
        patch = self._run(
            "diff", "--cached", "--binary", "--full-index", *base, cwd=self.work
        )
        numstat = self._text("diff", "--cached", "--numstat", *base, cwd=self.work)
        files = insertions = deletions = 0
        for line in numstat.splitlines():
            added, removed, _ = line.split("\t", 2)
            files += 1
            insertions += int(added) if added.isdigit() else 0
            deletions += int(removed) if removed.isdigit() else 0
        return PatchSnapshot(
            patch,
            hashlib.sha256(patch).hexdigest(),
            self.base_sha,
            files,
            insertions,
            deletions,
        )

    def checkpoint(self, label: str) -> Path:
        if not _LABEL.match(label):
            raise BridgeDenied(DenyReason.MALFORMED, "checkpoint label")
        snap = self.snapshot()
        manifest = {
            "label": label,
            "sha256": snap.sha256,
            "base_sha": snap.base_sha,
            "files": snap.files,
            "insertions": snap.insertions,
            "deletions": snap.deletions,
            "created_at": time.time(),
        }
        _atomic_private_write(
            self.checkpoints / f"{label}.json", json.dumps(manifest).encode()
        )
        patch_path = self.checkpoints / f"{label}.patch"
        _atomic_private_write(patch_path, snap.patch)
        return patch_path

    def agent_env(self, allow: Mapping[str, str]) -> dict[str, str]:
        for name in allow:
            if (
                not _ENV_NAME.match(name)
                or name.upper() in _FIXED_ENV
                or _CREDENTIAL_NAME.match(name)
            ):
                raise BridgeDenied(DenyReason.MALFORMED, "environment name not allowed")
        return {
            "PATH": self._path_env,
            "HOME": str(self.home),
            "TMPDIR": str(self.scratch),
            "LANG": "en_US.UTF-8",
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_SYSTEM": os.devnull,
            "GIT_TERMINAL_PROMPT": "0",
            **allow,
        }

    def cleanup(self, remove_checkpoints: bool = False) -> None:
        task_dir = self.task_dir
        if task_dir.is_symlink():
            raise BridgeDenied(
                DenyReason.PATH_OUTSIDE_WORKSPACE, "task directory is a link"
            )
        if not task_dir.is_dir():
            return
        for child in task_dir.iterdir():
            if child == self.checkpoints and not remove_checkpoints:
                continue
            _force_remove(child)
        if remove_checkpoints:
            task_dir.rmdir()

    def _git_env(self) -> dict[str, str]:
        return {
            "PATH": self._path_env,
            "HOME": str(self.home),
            "LC_ALL": "C",
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_SYSTEM": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_TERMINAL_PROMPT": "0",
        }

    def _text(self, *args: str, cwd: Path) -> str:
        return self._run(*args, cwd=cwd).decode("utf-8", "replace")

    def _run(self, *args: str, cwd: Path) -> bytes:
        command: Sequence[str] = (
            str(self._git),
            "-c",
            "core.fsmonitor=false",
            "-c",
            f"core.hooksPath={self._empty_hooks}",
            "-c",
            "protocol.ext.allow=never",
            *args,
        )
        done = subprocess.run(
            command,
            cwd=cwd,
            env=self._git_env(),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=GIT_TIMEOUT_SECONDS,
            check=False,
        )
        if done.returncode != 0:
            raise GitFailed(args[0], done.stderr.decode("utf-8", "replace"))
        return done.stdout

    def _resolve_ref(self, checkout: Path, base_ref: str) -> str:
        try:
            sha = self._text(
                "rev-parse",
                "--verify",
                "--end-of-options",
                f"{base_ref}^{{commit}}",
                cwd=checkout,
            ).strip()
        except GitFailed as exc:
            raise BridgeDenied(
                DenyReason.MALFORMED, "base ref does not resolve to a commit"
            ) from exc
        if not _SHA.match(sha):
            raise BridgeDenied(
                DenyReason.MALFORMED, "base ref does not resolve to a commit"
            )
        return sha

    def _clone(self, checkout: Path) -> None:
        self._run(
            "clone",
            "--no-hardlinks",
            "--no-checkout",
            f"--template={self._empty_hooks}",
            "--",
            str(checkout.resolve()),
            str(self.work),
            cwd=self.task_dir,
        )
        for remote in self._text("remote", cwd=self.work).split():
            self._run("remote", "remove", remote, cwd=self.work)
        self._run("config", "core.hooksPath", str(self._empty_hooks), cwd=self.work)
        self._run("checkout", "--quiet", "--detach", self.base_sha, cwd=self.work)


def _task_dir(root: Path, task_id: str) -> Path:
    if not _TASK_ID.match(task_id):
        raise BridgeDenied(DenyReason.MALFORMED, "task id")
    task_dir = (root / task_id).resolve()
    if task_dir.parent != root:
        raise BridgeDenied(
            DenyReason.PATH_OUTSIDE_WORKSPACE, "task directory escapes its root"
        )
    return task_dir


def _atomic_private_write(path: Path, data: bytes) -> None:
    temp = path.with_name(f".{path.name}.tmp")
    descriptor = os.open(
        temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600
    )
    with os.fdopen(descriptor, "wb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temp, path)


def _force_remove(path: Path) -> None:
    if path.is_symlink() or not path.is_dir():
        path.unlink(missing_ok=True)
        return
    path.chmod(0o700)
    for current, directories, _ in os.walk(path):
        for name in directories:
            child = Path(current, name)
            if not child.is_symlink():
                child.chmod(0o700)
    shutil.rmtree(path)

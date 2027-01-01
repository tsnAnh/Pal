from __future__ import annotations

import hashlib
import os
import re
import uuid
from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from disk_storage.holders import Holders, current_holders
from disk_storage.measure import measure
from disk_storage.paths import StoragePaths

_SCAN_DEPTH = 7
_SKIP = frozenset({"node_modules", ".venv", "venv", "site-packages", "Library", "installs", "tools"})
_GIT_SECONDS = 1800
_REFS_AT_ONCE = 500
_REMOTE = re.compile(r"(?:[a-z+]+://)?(?:[^@/]+@)?([^/:]+)(?::\d+)?[:/]+(.+?)(?:\.git)?/?$", re.IGNORECASE)


class GitShareError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class Clone:
    path: Path
    remote: str
    history_bytes: int


@dataclass(frozen=True, slots=True)
class Shared:
    path: Path
    saved_bytes: int
    skipped: str = ""


def normalized_remote(url: str) -> str:
    match = _REMOTE.fullmatch(url.strip())
    return f"{match[1].lower()}/{match[2].lower()}" if match else url.strip()


def _git(arguments: list[str], repository: Path) -> str:
    from hermes_cli._subprocess_compat import workspace_git
    from utils.git import run_git

    guarded = workspace_git(str(repository))
    if guarded is None:
        raise GitShareError("the project's git settings could not be checked")
    done = run_git(arguments, cwd=str(repository), env={**guarded[1], "GIT_OPTIONAL_LOCKS": "0"}, timeout=_GIT_SECONDS,
                   git=guarded[0])
    if done.returncode != 0:
        raise GitShareError(done.stderr.strip().splitlines()[-1] if done.stderr.strip() else f"git {arguments[0]} failed")
    return done.stdout


def _repositories(top: Path) -> Iterator[Path]:
    pending = [(top, 0)]
    while pending:
        folder, depth = pending.pop()
        try:
            with os.scandir(folder) as entries:
                children = [entry for entry in entries if entry.is_dir(follow_symlinks=False)]
        except OSError:
            continue
        if any(child.name == ".git" for child in children):
            yield folder
        elif depth < _SCAN_DEPTH:
            pending += [(Path(child.path), depth + 1) for child in children if child.name not in _SKIP]


def _unsuitable(repository: Path) -> str:
    git = repository / ".git"
    if (git / "objects" / "info" / "alternates").exists():
        return "it already borrows history from another folder"
    if (git / "shallow").exists():
        return "it only holds recent history"
    if any((git / "objects" / "pack").glob("*.promisor")):
        return "it downloads history when needed"
    return ""


def find_duplicates(root: Path) -> dict[str, list[Clone]]:
    groups: dict[str, list[Clone]] = defaultdict(list)
    for repository in _repositories(root):
        if repository.is_relative_to(StoragePaths(root).root / "cache" / "git") or _unsuitable(repository):
            continue
        try:
            remote = _git(["config", "--get", "remote.origin.url"], repository).strip()
        except GitShareError:
            continue
        size = measure([repository / ".git" / "objects"])
        if remote and size.complete:
            groups[normalized_remote(remote)].append(Clone(repository, remote, size.bytes))
    return {remote: clones for remote, clones in groups.items() if len(clones) > 1}


def _objects(repository: Path) -> str:
    listed = _git(["rev-list", "--all", "--reflog", "--objects", "--no-object-names"], repository)
    return hashlib.sha256("\n".join(sorted(listed.split())).encode()).hexdigest()


def _verify(repository: Path) -> None:
    _git(["fsck", "--full", "--no-dangling", "--no-progress"], repository)


def _tags(repository: Path) -> set[tuple[str, str]]:
    listed = _git(["for-each-ref", "--format=%(objectname) %(refname)", "refs/tags"], repository)
    return {(name, oid) for oid, _, name in (line.partition(" ") for line in listed.splitlines())}


def _share_common_tags(store: Path, clones: list[Clone]) -> None:
    common = set.intersection(*(_tags(clone.path) for clone in clones))
    stored = _tags(store)
    for name, _oid in stored - common:
        _git(["update-ref", "-d", name], store)
    wanted = sorted(f"+{name}:{name}" for name, _oid in common - stored)
    for start in range(0, len(wanted), _REFS_AT_ONCE):
        _git(["-c", "protocol.file.allow=always", "fetch", "--quiet", "--no-tags", "--no-auto-gc", str(clones[0].path),
              *wanted[start:start + _REFS_AT_ONCE]], store)


def _store(root: Path, remote: str, clones: list[Clone]) -> Path:
    store = root / "cache" / "git" / f"{hashlib.sha256(remote.encode()).hexdigest()[:24]}.git"
    if not (store / "HEAD").exists():
        store.mkdir(parents=True, exist_ok=True, mode=0o700)
        _git(["init", "--quiet", "--bare", "."], store)
    for clone in clones:
        _git(["-c", "protocol.file.allow=always", "fetch", "--quiet", "--no-tags", "--no-auto-gc", str(clone.path),
              "+refs/remotes/origin/*:refs/heads/*"], store)
    _share_common_tags(store, clones)
    _git(["repack", "-a", "-d", "-q"], store)
    _verify(store)
    return store


def _link_packs(store: Path, repository: Path) -> None:
    target = repository / ".git" / "objects" / "pack"
    for pack in sorted((store / "objects" / "pack").glob("pack-*.pack")):
        for suffix in (".rev", ".idx", ".pack"):
            source = pack.with_suffix(suffix)
            if not source.exists():
                continue
            staging = target / f"tmp_{uuid.uuid4().hex}{suffix}"
            os.link(source, staging)
            os.replace(staging, target / source.name)
        (target / f"{pack.stem}.keep").touch()


def share(root: Path, *, clones: dict[str, list[Clone]] | None = None, holders: Holders | None = None) -> list[Shared]:
    from disk_storage.ledger import reserve

    found: list[Shared] = []
    for remote, group in (clones if clones is not None else find_duplicates(root)).items():
        held = holders or current_holders()
        ready = [clone for clone in group if held.blocks(clone.path) is None]
        found += [Shared(clone.path, 0, "in use right now") for clone in group if clone not in ready]
        if len(ready) < 2:
            continue
        largest = max(clone.history_bytes for clone in ready)
        with reserve("share project history", 2 * largest + max(clone.history_bytes for clone in ready), target=root,
                     home=root, temporary=True):
            store = _store(root, remote, ready)
            counted: set[tuple[int, int]] = set()
            for clone in ready:
                found.append(_share_one(store, clone, counted))
    return found


def _share_one(store: Path, clone: Clone, counted: set[tuple[int, int]]) -> Shared:
    try:
        _verify(clone.path)
        before = _objects(clone.path)
        _link_packs(store, clone.path)
        _git(["repack", "-a", "-d", "-k", "-l", "-q"], clone.path)
        _verify(clone.path)
        if _objects(clone.path) != before:
            raise GitShareError("its history changed while it was being checked")
    except (GitShareError, OSError) as exc:
        return Shared(clone.path, 0, str(exc))
    after = measure([clone.path / ".git" / "objects"], seen_links=counted)
    return Shared(clone.path, clone.history_bytes - after.bytes)



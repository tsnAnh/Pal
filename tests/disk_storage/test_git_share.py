from __future__ import annotations

import os
import shutil
import subprocess

import pytest

from disk_storage.git_share import find_duplicates, normalized_remote, share
from disk_storage.holders import Holders
from disk_storage.measure import measure

pytestmark = pytest.mark.platforms("posix")


def git(folder, *arguments):
    return subprocess.run(["git", "-c", "user.name=a", "-c", "user.email=a@example.com", "-c", "commit.gpgsign=false", *arguments],
                          cwd=folder, check=True, capture_output=True, text=True, timeout=120).stdout.strip()


@pytest.fixture
def clones(root, tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    git(source, "init", "-q", "-b", "main")
    for number in range(4):
        (source / "blob").write_bytes(os.urandom(400_000))
        git(source, "add", ".")
        git(source, "commit", "-qm", f"c{number}")
    found = [root / "profiles" / bot / "workspace" / "repo" for bot in ("alpha", "beta")]
    for clone in found:
        clone.parent.mkdir(parents=True)
        git(tmp_path, "clone", "-q", source.as_uri(), str(clone))
    return found


def test_shared_history_keeps_private_work_private_and_survives_losing_the_store(root, clones):
    alpha, beta = clones
    (alpha / "secret").write_text("private", encoding="utf-8")
    git(alpha, "add", ".")
    git(alpha, "commit", "-qm", "private")
    private = git(alpha, "rev-parse", "HEAD")
    git(alpha, "reset", "-q", "--hard", "HEAD~1")
    (alpha / "blob").write_text("unsaved", encoding="utf-8")

    results = share(root, holders=Holders(frozenset(), True))

    assert all(not row.skipped for row in results) and sum(row.saved_bytes for row in results) > 1_200_000
    assert git(alpha, "cat-file", "-t", private) == "commit"
    assert (alpha / "blob").read_text(encoding="utf-8") == "unsaved"
    assert subprocess.run(["git", "cat-file", "-e", private], cwd=beta, capture_output=True, timeout=30, check=False).returncode
    shutil.rmtree(root / "cache" / "git")
    for clone in clones:
        git(clone, "gc", "-q", "--prune=now")
        git(clone, "fsck", "--full")


def test_only_tags_every_copy_has_are_shared(root, clones):
    alpha, beta = clones
    for clone, names in ((alpha, ("old", "mine")), (beta, ("old",))):
        for name in names:
            git(clone, "checkout", "-q", "--orphan", f"tmp-{name}")
            (clone / "blob").write_bytes((name * 300_000).encode())
            git(clone, "add", ".")
            subprocess.run(["git", "-c", "user.name=a", "-c", "user.email=a@example.com", "commit", "-qm", name], cwd=clone, check=True,
                           timeout=60, env={**os.environ, "GIT_AUTHOR_DATE": "2026-01-01T00:00:00Z", "GIT_COMMITTER_DATE": "2026-01-01T00:00:00Z"})
            git(clone, "tag", name)
            git(clone, "checkout", "-q", "-f", "main")
            git(clone, "branch", "-q", "-D", f"tmp-{name}")
    before = sum(measure([clone / ".git" / "objects"]).bytes for clone in clones)
    saved = sum(row.saved_bytes for row in share(root, holders=Holders(frozenset(), True)))
    after = measure([root / "cache" / "git", *(clone / ".git" / "objects" for clone in clones)]).bytes
    store = next((root / "cache" / "git").iterdir())
    assert git(store, "tag") == "old"
    assert git(alpha, "tag").split() == ["mine", "old"]
    assert abs(before - after - saved) < 200_000


def test_projects_in_use_are_left_alone(root, clones):
    held = Holders(frozenset(str(clone.resolve()) for clone in clones), True)
    assert {row.skipped for row in share(root, holders=held)} == {"in use right now"}


def test_one_project_has_one_name(root, clones):
    urls = ("git@github.com:Owner/Repo.git", "https://github.com/owner/repo", "ssh://git@github.com:22/owner/repo.git")
    assert {normalized_remote(url) for url in urls} == {"github.com/owner/repo"}
    assert len(find_duplicates(root)) == 1

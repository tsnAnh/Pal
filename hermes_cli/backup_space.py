from __future__ import annotations

from collections.abc import Iterable
from contextlib import AbstractContextManager, suppress
from pathlib import Path

from disk_storage.ledger import reserve


def _sizes(paths: Iterable[Path]) -> Iterable[int]:
    for path in paths:
        with suppress(OSError):
            if path.is_file():
                yield path.stat().st_size


def snapshot_space(home: Path, names: Iterable[str], max_file_size: int | None) -> AbstractContextManager[None]:
    sources = [home / name for name in names]
    files = (path for source in sources for path in (source.rglob("*") if source.is_dir() else (source,)))
    needed = sum(size for size in _sizes(files) if max_file_size is None or size <= max_file_size)
    return reserve("safety copy", needed, home=home)


def archive_space(archive: Path, root: Path, files: Iterable[tuple[Path, Path]]) -> AbstractContextManager[None]:
    needed = sum(_sizes(source for source, _name in files))
    return reserve("backup", needed, target=archive.parent, home=root, shared=True)

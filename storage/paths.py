from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, slots=True)
class StoragePaths:
    root: Path

    @property
    def state(self) -> Path:
        return self.root / "runtime" / "storage"

    @property
    def ledger_lock(self) -> Path:
        return self.state / "ledger.lock"

    @property
    def work_lock(self) -> Path:
        return self.state / "work.lock"

    @property
    def accounting_lock(self) -> Path:
        return self.state / "accounting.lock"

    @property
    def reservations(self) -> Path:
        return self.state / "reservations"

    @property
    def usage(self) -> Path:
        return self.state / "usage.json"

    @property
    def log(self) -> Path:
        return self.root / "logs" / "storage-reclaim.log"

    def prepare(self) -> None:
        from storage_space import NO_SPACE_ERRNOS, release_reserve

        try:
            self._create()
        except OSError as exc:
            if exc.errno not in NO_SPACE_ERRNOS or not release_reserve():
                raise
            self._create()

    def _create(self) -> None:
        self.reservations.mkdir(parents=True, exist_ok=True, mode=0o700)
        for lock in (self.ledger_lock, self.work_lock, self.accounting_lock):
            lock.touch(mode=0o600, exist_ok=True)


def existing(path: Path) -> Path:
    while not path.exists() and path != path.parent:
        path = path.parent
    return path


def bot_homes(root: Path) -> dict[str, Path]:
    from hermes_constants import named_profile_is_live

    homes = {"default": root}
    profiles = root / "profiles"
    if profiles.is_dir():
        homes.update((home.name, home) for home in sorted(profiles.iterdir())
                     if not home.is_symlink() and named_profile_is_live(home))
    return homes


def bot_name_for(root: Path, home: Path) -> str:
    return home.name if home.parent == root / "profiles" else "default"

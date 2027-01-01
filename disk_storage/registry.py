from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from enum import Enum
from pathlib import Path

from disk_storage.levels import Level
from disk_storage.paths import bot_homes


class Scope(str, Enum):
    BOT = "bot"
    SHARED = "shared"
    EXTERNAL = "external"


class Kind(str, Enum):
    IRREPLACEABLE = "irreplaceable"
    REBUILDABLE = "rebuildable"
    CACHE = "cache"
    TEMPORARY = "temporary"


class Cleaner(str, Enum):
    NONE = "none"
    EXISTING = "existing"
    AGED_ENTRIES = "aged_entries"
    BROWSER_CACHE = "browser_cache"
    PINNED_TOOLS = "pinned_tools"
    PACKAGE_CACHE = "package_cache"
    OFFICIAL_COMMAND = "official_command"


@dataclass(frozen=True, slots=True)
class StorageClass:
    key: str
    title: str
    scope: Scope
    kind: Kind
    patterns: tuple[str, ...]
    why_kept: str
    cleaner: Cleaner = Cleaner.NONE
    level: Level = Level.NORMAL
    days_setting: str = ""
    entry_suffix: str = ""
    command: tuple[str, ...] = ()

    @property
    def reclaims(self) -> bool:
        return self.cleaner not in (Cleaner.NONE, Cleaner.EXISTING)


_BROWSER = "bot-desktop/browser-profile"
_BROWSER_CACHES = (
    f"{_BROWSER}/*/Cache", f"{_BROWSER}/*/Code Cache", f"{_BROWSER}/*/GPUCache", f"{_BROWSER}/*/DawnGraphiteCache",
    f"{_BROWSER}/*/DawnWebGPUCache", f"{_BROWSER}/GrShaderCache", f"{_BROWSER}/GraphiteDawnCache",
    f"{_BROWSER}/ShaderCache", f"{_BROWSER}/component_crx_cache", f"{_BROWSER}/extensions_crx_cache")

_OWNED = "This belongs to your bot and can't be rebuilt."
_AUTOMATIC = "Already cleaned up on its own schedule."
_IN_DATE = "Recent files are kept."

BOT_CLASSES: tuple[StorageClass, ...] = (
    StorageClass("chats", "Chats", Scope.BOT, Kind.IRREPLACEABLE,
                 ("state.db", "state.db-wal", "state.db-shm", "state.db-journal", "sessions"), _OWNED),
    StorageClass("memory", "Memory, skills and settings", Scope.BOT, Kind.IRREPLACEABLE,
                 ("memories", "skills", "plugins", "cron", "hooks", "config.yaml", ".env", "auth.json", "SOUL.md",
                  "profile.yaml", "pairing", "platforms", "mcp-tokens", "connectors", ".curator_backups",
                  "config-backups", "chat_slack", "chat_discord", "bot_mode", "bot-mode"), _OWNED),
    StorageClass("workspace", "Work files", Scope.BOT, Kind.IRREPLACEABLE, ("workspace", "projects"), _OWNED),
    StorageClass("installed_tools", "Tools the bot installed", Scope.BOT, Kind.IRREPLACEABLE,
                 ("opt", "services", "mcp-installs"), "Your bot set these up, so only you can remove them."),
    StorageClass("attachments", "Files you sent", Scope.BOT, Kind.IRREPLACEABLE,
                 ("attachments", "uploads", "images", "composer-pastes", "downloads"), _OWNED),
    StorageClass("generated", "Images and videos the bot made", Scope.BOT, Kind.IRREPLACEABLE,
                 ("cache/generated", "cache/citations"), _OWNED),
    StorageClass("browser_logins", "Browser sign-ins", Scope.BOT, Kind.IRREPLACEABLE,
                 ("bot-desktop", "browser_profiles", "browser-profiles"), "Deleting this would sign your bot out of websites."),
    StorageClass("browser_cache", "Browser cache", Scope.BOT, Kind.CACHE, _BROWSER_CACHES,
                 "It is cleared only while the bot's browser is closed and space is low.",
                 Cleaner.BROWSER_CACHE, Level.LOW),
    StorageClass("browser_tasks", "Browser task files", Scope.BOT, Kind.TEMPORARY, ("cache/browser-use/workspace",),
                 _IN_DATE, Cleaner.AGED_ENTRIES, days_setting="browser_task_days"),
    StorageClass("update_snapshots", "Copies made before updates", Scope.BOT, Kind.REBUILDABLE, ("state-snapshots",),
                 "The newest copies are kept so an update can be undone.", Cleaner.AGED_ENTRIES,
                 days_setting="snapshot_days", entry_suffix="-pre-update"),
    StorageClass("backups", "Backups", Scope.BOT, Kind.IRREPLACEABLE, ("backups",), _OWNED),
    StorageClass("checkpoints", "Undo history for files", Scope.BOT, Kind.REBUILDABLE, ("checkpoints",),
                 _AUTOMATIC, Cleaner.EXISTING),
    StorageClass("tool_results", "Saved tool results", Scope.BOT, Kind.TEMPORARY,
                 ("cache/web", "cache/exec", "cache/video", "cache/vision"), _IN_DATE, Cleaner.AGED_ENTRIES,
                 days_setting="temp_days"),
    StorageClass("chat_archive", "Long tool output in chats", Scope.BOT, Kind.IRREPLACEABLE,
                 ("cache/spillover", "cache/pruned", "cache/delegation"), "Chats still refer to this.", Cleaner.EXISTING),
    StorageClass("media_cache", "Received media", Scope.BOT, Kind.CACHE,
                 ("cache/images", "cache/audio", "cache/videos", "cache/documents", "cache/screenshots", "image_cache",
                  "audio_cache"), _AUTOMATIC, Cleaner.EXISTING),
    StorageClass("scratch", "Temporary files", Scope.BOT, Kind.TEMPORARY,
                 ("cache/scratch", "cache/terminal", "cache/terminal-output", "cache/browser"), _AUTOMATIC, Cleaner.EXISTING),
    StorageClass("logs", "Logs", Scope.BOT, Kind.TEMPORARY, ("logs",), _AUTOMATIC, Cleaner.EXISTING),
)

SHARED_CLASSES: tuple[StorageClass, ...] = (
    StorageClass("pinned_tools", "Browser and tools", Scope.SHARED, Kind.REBUILDABLE, ("tools", "installs"),
                 "Versions in use are kept.", Cleaner.PINNED_TOOLS),
    StorageClass("package_cache", "Download cache", Scope.SHARED, Kind.CACHE, ("cache/uv", "cache/pnpm", "cache/partials"),
                 "It is trimmed only when space is very low.", Cleaner.PACKAGE_CACHE, Level.HIGH),
    StorageClass("git_store", "Shared project history", Scope.SHARED, Kind.REBUILDABLE, ("cache/git",),
                 "Projects share this, so it saves space."),
    StorageClass("app", "The app itself", Scope.SHARED, Kind.REBUILDABLE, ("hermes-agent", "runtime", "bin"), "Your bots need this to run."),
    StorageClass("boards", "Task boards", Scope.SHARED, Kind.IRREPLACEABLE,
                 ("kanban", "kanban.db", "kanban.db-wal", "kanban.db-shm"), "This is your data and can't be rebuilt."),
    StorageClass("bot_computers", "Shared browser sign-ins", Scope.SHARED, Kind.IRREPLACEABLE, ("bot-computers",),
                 "Deleting this would sign your bots out of websites."),
    StorageClass("code_checkouts", "Coding projects", Scope.SHARED, Kind.IRREPLACEABLE, ("faker-kit",),
                 "These can hold work that was never uploaded."),
    StorageClass("reserve", "Emergency space", Scope.SHARED, Kind.REBUILDABLE, (".disk_reserve",),
                 "Used to recover when the disk is full."),
)

EXTERNAL_CLASSES: tuple[StorageClass, ...] = (
    StorageClass("kiri", "Kiri containers", Scope.EXTERNAL, Kind.REBUILDABLE, ("Library/Application Support/Kiri",),
                 "Another app owns this.", Cleaner.OFFICIAL_COMMAND, Level.HIGH, command=("kiri", "storage", "reclaim")),
    StorageClass("simulators", "iPhone simulators", Scope.EXTERNAL, Kind.REBUILDABLE, ("Library/Developer/CoreSimulator/Devices",),
                 "Another app owns this.", Cleaner.OFFICIAL_COMMAND, Level.HIGH,
                 command=("xcrun", "simctl", "delete", "unavailable")),
    StorageClass("pnpm", "JavaScript packages", Scope.EXTERNAL, Kind.CACHE, ("Library/pnpm/store",),
                 "Another app owns this.", Cleaner.OFFICIAL_COMMAND, Level.HIGH, command=("pnpm", "store", "prune")),
)

ALL_CLASSES = (*BOT_CLASSES, *SHARED_CLASSES, *EXTERNAL_CLASSES)
BY_KEY = {row.key: row for row in ALL_CLASSES}
UNKNOWN_KEY = "unknown"
UNKNOWN_TITLE = "Other files"
UNKNOWN_WHY = "Not recognized, so never deleted."


def _linked_below(home: Path, path: Path) -> bool:
    current = home
    for part in path.relative_to(home).parts:
        current = current / part
        if current.is_symlink():
            return True
    return False


def class_paths(row: StorageClass, home: Path) -> list[Path]:
    found: list[Path] = []
    for pattern in row.patterns:
        matches = home.glob(pattern) if "*" in pattern else [home / pattern]
        found += [path for path in matches if path.exists() and not _linked_below(home, path)]
    return found


def classes_for(home: Path, root: Path) -> tuple[StorageClass, ...]:
    return (*BOT_CLASSES, *SHARED_CLASSES) if home == root else BOT_CLASSES


def _stray_profiles(root: Path) -> Iterator[Path]:
    homes = set(bot_homes(root).values())
    yield from (child for child in sorted((root / "profiles").iterdir()) if child not in homes)


def unknown_paths(home: Path, root: Path) -> Iterator[Path]:
    if home == root and (root / "profiles").is_dir():
        yield from _stray_profiles(root)
    known = {path for row in classes_for(home, root) for path in class_paths(row, home)}
    parents = {parent for path in known for parent in path.parents if parent != home and parent.is_relative_to(home)}
    pending = [home]
    while pending:
        for child in sorted(pending.pop().iterdir()):
            if child in known or (home == root and child == root / "profiles"):
                continue
            if child in parents and not any(child.is_relative_to(path) for path in known):
                pending.append(child)
            else:
                yield child

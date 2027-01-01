from __future__ import annotations

from typing import Literal

from pydantic import Field

from .base import Params, Result, WireEnum
from .registry import method


class StorageLevel(WireEnum):
    normal = "normal"
    low = "low"
    high = "high"
    critical = "critical"


class StorageMode(WireEnum):
    off = "off"
    report = "report"
    protect = "protect"
    enforce = "enforce"


class StorageType(Result):
    key: str
    title: str
    kind: Literal["irreplaceable", "rebuildable", "cache", "temporary", "unknown"]
    bytes: int
    complete: bool
    why_kept: str
    can_clean: bool


class StorageBot(Result):
    profile: str
    bytes: int
    limit_bytes: int
    over_limit: bool
    measured: bool
    types: list[StorageType]


class StorageUsage(Result):
    level: StorageLevel
    mode: StorageMode
    free_bytes: int
    total_bytes: int
    floor_bytes: int
    promised_bytes: int
    used_bytes: int
    budget_bytes: int
    measured: bool
    complete: bool
    measured_at: float | None = None
    cleanable_bytes: int
    cleaning: bool
    last_clean_bytes: int
    last_clean_at: float | None = None
    bots: list[StorageBot]
    shared: list[StorageType]
    other_apps: list[StorageType]


class StorageCleanItem(Result):
    profile: str
    key: str
    title: str
    bytes: int


class StorageCleanPreview(Result):
    bytes: int
    items: list[StorageCleanItem]


class StorageCleanStarted(Result):
    started: bool


class StorageConfigureParams(Params):
    automatic_clean_up: bool | None = None
    bot: str | None = Field(default=None, min_length=1, max_length=64)
    limit_gb: float | None = Field(default=None, ge=0, le=100000)


method("storage.usage", params=Params, result=StorageUsage,
       doc="Disk space by bot and type on the computer running Pal, from the last measurement. Owner only (4403 "
           "secondary profile); not a model tool.")
method("storage.clean.preview", params=Params, result=StorageCleanPreview,
       doc="What a clean-up would delete now, by bot and type. Deletes nothing. Owner only.")
method("storage.clean", params=Params, result=StorageCleanStarted,
       doc="Start a clean-up of data that rebuilds itself. started is false when one is already running; storage.usage "
           "reports progress and the result. Owner only.")
method("storage.configure", params=StorageConfigureParams, result=StorageUsage,
       doc="Turn automatic clean-up on or off, or set one bot's limit in GB (0 means no limit). Owner only.")

"""``hermes.desktop.long_frames.sum``: the closed dimension sets schema checks validate stored rows against.

The contract imports this module at import time: stdlib only.
"""

from __future__ import annotations

DESKTOP_LONG_FRAMES_METRIC = "hermes.desktop.long_frames.sum"
DESKTOP_LONG_FRAME_BUCKETS = frozenset({"50ms_to_100ms", "100ms_to_250ms", "250ms_to_1s", "1s_to_5s", "gte_5s"})
DESKTOP_LONG_FRAME_FIELDS = frozenset({"desktop_os", "frame_bucket", "visible_minutes_bucket"})
DESKTOP_OS_FAMILIES = frozenset({"linux", "macos", "windows"})
# Values a row's ``frame_bucket`` may carry: the duration buckets, or ``none`` for a clean visible day.
DESKTOP_LONG_FRAME_ROW_BUCKETS = DESKTOP_LONG_FRAME_BUCKETS | {"none"}

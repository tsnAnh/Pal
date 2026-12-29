"""Size a compaction's kept tail by what the provider charges, not by what the rough estimate says.

The first provider-confirmed prompt after a compaction pairs the real count with the estimate of that very request.
That ratio scales the next tail budget, and ``depth`` steers the real result toward ``POST_COMPACTION_TARGET_FRACTION``
of the trigger: it shrinks the tail after a compaction that left too little room and relaxes back toward the
configured tail once there is room to spare.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

POST_COMPACTION_TARGET_FRACTION = 0.6
MAX_REAL_PER_ROUGH = 4.0
MIN_DEPTH = 0.25


@dataclass(frozen=True)
class TailCalibration:
    """``real_per_rough``: provider tokens per estimated token, never below 1 so an overcounting estimate leaves
    the configured tail alone. ``depth``: extra shrink while the last compaction left too little room."""

    real_per_rough: float = 1.0
    depth: float = 1.0

    def scaled_budget(self, budget: int) -> int:
        return max(1, int(budget * self.depth / self.real_per_rough))

    def after_first_usage(self, *, real_tokens: int, rough_tokens: int, threshold_tokens: int) -> TailCalibration:
        if real_tokens <= 0 or rough_tokens <= 0 or threshold_tokens <= 0:
            return self
        depth = self.depth * POST_COMPACTION_TARGET_FRACTION * threshold_tokens / real_tokens
        return replace(
            self,
            real_per_rough=min(MAX_REAL_PER_ROUGH, max(1.0, real_tokens / rough_tokens)),
            depth=min(1.0, max(MIN_DEPTH, depth)),
        )

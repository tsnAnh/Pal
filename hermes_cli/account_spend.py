from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Optional

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ProviderSpend:
    period_days: int
    usd: Optional[float]
    input_tokens: int
    output_tokens: int

    def to_wire(self) -> dict:
        return {"period_days": self.period_days, "usd": self.usd,
                "input_tokens": self.input_tokens, "output_tokens": self.output_tokens}


def _state_db_path():
    from hermes_constants import get_hermes_home

    return get_hermes_home() / "state.db"


def spend_by_provider(period_days: int, *, now: Optional[float] = None) -> Optional[dict[str, ProviderSpend]]:
    from hermes_cli.models import normalize_provider
    from persistence.core.errors import STORE_FAILURES
    from persistence_assembly import open_persistence_reader

    db_path = _state_db_path()
    try:
        if db_path.stat().st_size <= 0:
            return None
    except OSError:
        return None
    cutoff = (time.time() if now is None else now) - period_days * 86400
    try:
        with open_persistence_reader(db_path) as reader:
            rows = _spend_rows(reader.usage_analytics.insight_model_usage(started_since=cutoff))
    except (*STORE_FAILURES, OSError):
        logger.debug("Provider spend read failed", exc_info=True)
        return None
    spend: dict[str, ProviderSpend] = {}
    for row in rows:
        provider = normalize_provider(str(row["provider"]))
        previous = spend.get(provider)
        usd = float(row["usd"]) if row["priced_rows"] else None
        spend[provider] = ProviderSpend(
            period_days=period_days,
            usd=usd if previous is None else _sum_usd(previous.usd, usd),
            input_tokens=int(row["input_tokens"]) + (previous.input_tokens if previous else 0),
            output_tokens=int(row["output_tokens"]) + (previous.output_tokens if previous else 0),
        )
    return spend


def _spend_rows(usage: list[dict]) -> list[dict]:
    by_provider: dict[str, dict] = {}
    for row in usage:
        provider = row.get("billing_provider") or ""
        if not provider:
            continue
        total = by_provider.setdefault(
            provider, {"provider": provider, "input_tokens": 0, "output_tokens": 0, "usd": 0.0, "priced_rows": 0})
        total["input_tokens"] += int(row.get("input_tokens") or 0)
        total["output_tokens"] += int(row.get("output_tokens") or 0)
        actual, estimated = row.get("actual_cost_usd") or 0, row.get("estimated_cost_usd") or 0
        total["usd"] += actual if actual > 0 else estimated
        total["priced_rows"] += 1 if row.get("cost_status") not in (None, "unknown") else 0
    return list(by_provider.values())


def _sum_usd(first: Optional[float], second: Optional[float]) -> Optional[float]:
    if first is None:
        return second
    return first if second is None else first + second


def empty_spend(period_days: int) -> ProviderSpend:
    return ProviderSpend(period_days=period_days, usd=0.0, input_tokens=0, output_tokens=0)

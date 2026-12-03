from __future__ import annotations

import json
import time
from pathlib import Path

from gateway.initiative.notice import ago
from gateway.initiative.settings import load_settings
from gateway.initiative.store import Store

TOLD_SHOWN = 10


def snapshot(home, now: float | None = None) -> dict:
    home, now = Path(home), time.time() if now is None else now
    settings = load_settings(home)
    base = {"enabled": settings.enabled, "sources": sorted(settings.sources) if settings.sources else None}
    if not (home / "state.db").is_file():
        return {**base, "pending": [], "told": [], "counts": {}}
    store = Store(home)
    return {**base,
            "pending": [{"story": p.signal.story, "source": p.signal.source, "urgent": p.signal.urgent,
                         "age_seconds": round(now - p.received_at)} for p in store.pending()],
            "told": [{"story": s.story, "told_ago_seconds": round(now - s.told_at), "times": s.times,
                      "summary": s.summary} for s in store.recent_stories(TOLD_SHOWN)],
            "counts": store.counts()}


def render(info: dict, *, as_json: bool = False) -> str:
    if as_json:
        return json.dumps(info, ensure_ascii=False, indent=2)
    state = "on" if info["enabled"] else "off"
    sources = ", ".join(info["sources"]) if info["sources"] else "all available"
    lines = [f"Initiative: {state}. Sources: {sources}."]
    pending = info["pending"]
    lines.append(f"Waiting to be told: {len(pending)}." if pending else "Nothing waiting to be told.")
    lines += [f"  {p['source']} {p['story']} ({ago(p['age_seconds'])}{', urgent' if p['urgent'] else ''})"
              for p in pending]
    if info["told"]:
        lines.append("Told:")
        lines += [f"  {t['story']} ({ago(t['told_ago_seconds'])}, {t['times']}x): {t['summary']}" for t in info["told"]]
    return "\n".join(lines)

"""The parent channel of a Discord thread, as the gateway recorded it on the thread's inbound messages."""

from __future__ import annotations

import logging
from typing import Optional

logger = logging.getLogger(__name__)


def recorded_thread_parent(profile: str, thread_id: str) -> Optional[str]:
    """None when *profile*'s sessions name no parent for *thread_id*, or more than one, or cannot be read."""
    from persistence_assembly import open_persistence_reader

    try:
        with open_persistence_reader(profile) as store:
            entries = store.sessions.list_gateway_sessions(platform="discord", active_only=False)
    except Exception:
        logger.warning("cannot confirm the parent channel of Discord thread %s for profile %s",
                       thread_id, profile, exc_info=True)
        return None
    origins = (entry.session.origin or {} for entry in entries)
    parents = {str(origin["parent_chat_id"]) for origin in origins
               if str(origin.get("thread_id") or "") == thread_id and origin.get("parent_chat_id")}
    return parents.pop() if len(parents) == 1 else None

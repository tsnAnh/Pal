"""A text marker for the update downgrade guard of v0.22.7..v0.23.1, and the title constants outside plugins import.

Those updaters read the target tree's root ``hermes_state*.py`` for the runtime ledger table below and refuse the
update as a downgrade when no file carries it. The session store lives in ``persistence/sqlite/``; this file keeps
the text so a host on one of those releases can still update.

The Honcho memory plugin (plugin-catalog/honcho.yaml) imports the two title-provenance constants from here at module
top level, so without them it never registers. They are the values stored in ``sessions.title_source``, so they
cannot change without a data migration; the storage layer keeps its own copy and the code outside it may not import it.
"""

TITLE_SOURCE_DERIVED = "derived"
TITLE_SOURCE_LLM = "llm"

__all__ = ["TITLE_SOURCE_DERIVED", "TITLE_SOURCE_LLM", "REACH_OFFERS_SQL", "BOT_THREAD_EVENTS_SQL"]


REACH_OFFERS_SQL = """
CREATE TABLE IF NOT EXISTS reach_offers (
    offer_id TEXT PRIMARY KEY,
    producer_key TEXT NOT NULL UNIQUE,
    domain TEXT NOT NULL,
    kind TEXT NOT NULL,
    consent TEXT NOT NULL,
    title TEXT NOT NULL,
    created_at REAL NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('routing', 'alerted', 'landed_silent', 'suppressed', 'deferred', 'unknown')),
    reason TEXT NOT NULL DEFAULT '',
    not_before REAL,
    route_json TEXT,
    attempts_json TEXT NOT NULL DEFAULT '[]',
    alerted_at REAL,
    outcome TEXT CHECK (outcome IN ('shown', 'acted', 'dismissed', 'expired')),
    outcome_at REAL,
    outcome_device TEXT
);
CREATE INDEX IF NOT EXISTS idx_reach_offers_created ON reach_offers(created_at);
CREATE INDEX IF NOT EXISTS idx_reach_offers_deferred ON reach_offers(not_before) WHERE status = 'deferred';
"""

BOT_THREAD_EVENTS_SQL = """
CREATE TABLE IF NOT EXISTS bot_thread_events (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    rev INTEGER NOT NULL,
    thread_id TEXT NOT NULL,
    thread_key TEXT NOT NULL,
    exchange_id TEXT NOT NULL,
    delivery_id TEXT NOT NULL,
    direction TEXT NOT NULL CHECK (direction IN ('out', 'in')),
    part TEXT NOT NULL CHECK (part IN ('message', 'reply')),
    body TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('pending', 'delivered', 'unknown', 'answered', 'failed')),
    reason TEXT NOT NULL DEFAULT '',
    occurred_at REAL NOT NULL,
    lane TEXT NOT NULL CHECK (lane IN ('local', 'relay', 'peer')),
    counterpart_json TEXT NOT NULL,
    anchor_session_id TEXT,
    source TEXT NOT NULL DEFAULT 'live' CHECK (source IN ('live', 'backfill')),
    UNIQUE (exchange_id, part),
    CHECK (part = 'message' OR status = 'answered')
);
CREATE INDEX IF NOT EXISTS idx_bot_thread_events_thread ON bot_thread_events(thread_id, occurred_at, seq);
CREATE INDEX IF NOT EXISTS idx_bot_thread_events_rev ON bot_thread_events(rev);
CREATE INDEX IF NOT EXISTS idx_bot_thread_events_anchor ON bot_thread_events(anchor_session_id)
    WHERE anchor_session_id IS NOT NULL;
CREATE TABLE IF NOT EXISTS bot_thread_peer_origins (
    peer_name TEXT PRIMARY KEY,
    origin TEXT NOT NULL,
    learned_at REAL NOT NULL
);
"""

# CREATE TABLE IF NOT EXISTS session_admissions

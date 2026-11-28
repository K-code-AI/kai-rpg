-- 0007: simulation (Phase 7)
--
-- 1) memory.source gains 'simulation': approved tick events become ordinary,
--    recallable memories with honest provenance. SQLite cannot ALTER a CHECK,
--    so memory is rebuilt via the documented procedure. Rowids are preserved,
--    so the external-content FTS index stays valid and only the triggers need
--    recreating. Nothing references memory by FK, so the swap is safe.

CREATE TABLE memory_new (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    campaign_id    INTEGER NOT NULL REFERENCES campaign (id) ON DELETE CASCADE,
    character_id   INTEGER REFERENCES character (id) ON DELETE CASCADE,
    kind           TEXT NOT NULL DEFAULT 'fact' CHECK (kind IN ('fact', 'event', 'summary')),
    content        TEXT NOT NULL CHECK (length(trim(content)) > 0),
    importance     INTEGER NOT NULL DEFAULT 3 CHECK (importance BETWEEN 1 AND 5),
    status         TEXT NOT NULL DEFAULT 'accepted' CHECK (status IN ('pending', 'accepted', 'rejected')),
    pinned         INTEGER NOT NULL DEFAULT 0 CHECK (pinned IN (0, 1)),
    source         TEXT NOT NULL DEFAULT 'manual'
                   CHECK (source IN ('manual', 'extraction', 'summary', 'simulation')),
    source_turn_id TEXT,
    created_at     TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at     TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

INSERT INTO memory_new (id, campaign_id, character_id, kind, content, importance,
                        status, pinned, source, source_turn_id, created_at, updated_at)
SELECT id, campaign_id, character_id, kind, content, importance,
       status, pinned, source, source_turn_id, created_at, updated_at
FROM memory;

DROP TABLE memory;
ALTER TABLE memory_new RENAME TO memory;

CREATE INDEX idx_memory_campaign ON memory (campaign_id, status);
CREATE INDEX idx_memory_character ON memory (character_id);

CREATE TRIGGER memory_ai AFTER INSERT ON memory BEGIN
    INSERT INTO memory_fts (rowid, content) VALUES (new.id, new.content);
END;

CREATE TRIGGER memory_ad AFTER DELETE ON memory BEGIN
    INSERT INTO memory_fts (memory_fts, rowid, content) VALUES ('delete', old.id, old.content);
END;

CREATE TRIGGER memory_au AFTER UPDATE OF content ON memory BEGIN
    INSERT INTO memory_fts (memory_fts, rowid, content) VALUES ('delete', old.id, old.content);
    INSERT INTO memory_fts (rowid, content) VALUES (new.id, new.content);
END;

-- 2) One simulation clock per campaign. story_time is in-world time
--    (ISO 'YYYY-MM-DDTHH:MM'); tick_minutes is how far one tick advances it;
--    tick_interval_seconds is the real-time gap between ticks. last_tick_at
--    is real wall time (UTC) of the last completed tick.

CREATE TABLE sim_clock (
    campaign_id           INTEGER PRIMARY KEY REFERENCES campaign (id) ON DELETE CASCADE,
    story_time            TEXT NOT NULL,
    tick_minutes          INTEGER NOT NULL DEFAULT 60 CHECK (tick_minutes BETWEEN 1 AND 1440),
    tick_interval_seconds INTEGER NOT NULL DEFAULT 300 CHECK (tick_interval_seconds >= 30),
    enabled               INTEGER NOT NULL DEFAULT 0 CHECK (enabled IN (0, 1)),
    last_tick_at          TEXT,
    tick_count            INTEGER NOT NULL DEFAULT 0
);

-- Tick proposals. Status lifecycle matches the other human-gated queues:
-- pending -> applied (memory_id links the canon memory it became) | rejected.

CREATE TABLE sim_event (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    campaign_id INTEGER NOT NULL REFERENCES campaign (id) ON DELETE CASCADE,
    tick       INTEGER NOT NULL,
    text       TEXT NOT NULL CHECK (length(trim(text)) BETWEEN 1 AND 240),
    importance INTEGER NOT NULL DEFAULT 2 CHECK (importance BETWEEN 1 AND 5),
    status     TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'applied', 'rejected')),
    memory_id  INTEGER REFERENCES memory (id) ON DELETE SET NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    resolved_at TEXT
);

CREATE INDEX idx_sim_event_campaign ON sim_event (campaign_id, status);

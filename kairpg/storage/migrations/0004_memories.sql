-- 0004: memories with FTS5 full-text search (Phase 4)
-- character_id NULL = campaign-wide memory; set = personal to that character
-- (personal facts follow the Phase 3 isolation rule at prompt assembly).
-- status: 'pending' = AI-suggested, awaiting the human review queue;
--         'accepted' = canon, eligible for recall; 'rejected' = kept for audit.

CREATE TABLE memory (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    campaign_id    INTEGER NOT NULL REFERENCES campaign (id) ON DELETE CASCADE,
    character_id   INTEGER REFERENCES character (id) ON DELETE CASCADE,
    kind           TEXT NOT NULL DEFAULT 'fact' CHECK (kind IN ('fact', 'event', 'summary')),
    content        TEXT NOT NULL CHECK (length(trim(content)) > 0),
    importance     INTEGER NOT NULL DEFAULT 3 CHECK (importance BETWEEN 1 AND 5),
    status         TEXT NOT NULL DEFAULT 'accepted' CHECK (status IN ('pending', 'accepted', 'rejected')),
    pinned         INTEGER NOT NULL DEFAULT 0 CHECK (pinned IN (0, 1)),
    source         TEXT NOT NULL DEFAULT 'manual' CHECK (source IN ('manual', 'extraction', 'summary')),
    source_turn_id TEXT,
    created_at     TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at     TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE INDEX idx_memory_campaign ON memory (campaign_id, status);
CREATE INDEX idx_memory_character ON memory (character_id);

-- External-content FTS5 index: stores only the index, content lives in memory.
CREATE VIRTUAL TABLE memory_fts USING fts5 (
    content,
    content='memory',
    content_rowid='id',
    tokenize='porter unicode61'
);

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

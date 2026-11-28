-- 0005: authored worlds + lore entries (Phase 5)
-- Worlds are STATIC canon the author writes; Phase 4 memories are DYNAMIC
-- facts learned in play. Separate tables, separate prompt sections.

CREATE TABLE world (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL COLLATE NOCASE UNIQUE,
    genre       TEXT NOT NULL DEFAULT '',
    tone        TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    CHECK (length(trim(name)) > 0)
);

CREATE TABLE world_entry (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    world_id   INTEGER NOT NULL REFERENCES world (id) ON DELETE CASCADE,
    kind       TEXT NOT NULL DEFAULT 'lore'
               CHECK (kind IN ('location', 'item', 'faction', 'concept', 'lore')),
    name       TEXT NOT NULL,
    summary    TEXT NOT NULL DEFAULT '',
    details    TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    UNIQUE (world_id, name COLLATE NOCASE),
    CHECK (length(trim(name)) > 0)
);

CREATE INDEX idx_world_entry_world ON world_entry (world_id, kind);

-- FTS over name + summary (external content, same pattern as 0004).
CREATE VIRTUAL TABLE world_entry_fts USING fts5 (
    name,
    summary,
    content='world_entry',
    content_rowid='id',
    tokenize='porter unicode61'
);

CREATE TRIGGER world_entry_ai AFTER INSERT ON world_entry BEGIN
    INSERT INTO world_entry_fts (rowid, name, summary) VALUES (new.id, new.name, new.summary);
END;

CREATE TRIGGER world_entry_ad AFTER DELETE ON world_entry BEGIN
    INSERT INTO world_entry_fts (world_entry_fts, rowid, name, summary)
    VALUES ('delete', old.id, old.name, old.summary);
END;

CREATE TRIGGER world_entry_au AFTER UPDATE OF name, summary ON world_entry BEGIN
    INSERT INTO world_entry_fts (world_entry_fts, rowid, name, summary)
    VALUES ('delete', old.id, old.name, old.summary);
    INSERT INTO world_entry_fts (rowid, name, summary) VALUES (new.id, new.name, new.summary);
END;

-- A campaign references one world; deleting a world leaves campaigns intact
-- with world_id set back to NULL.
ALTER TABLE campaign ADD COLUMN world_id INTEGER REFERENCES world (id) ON DELETE SET NULL;

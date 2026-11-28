-- 0006: RPG mechanics (Phase 6)
-- Python owns the math and the state; the model may only suggest changes,
-- which land in `state_change` as pending and apply only through a human.

CREATE TABLE character_stat (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    character_id INTEGER NOT NULL REFERENCES character (id) ON DELETE CASCADE,
    stat_key     TEXT NOT NULL CHECK (stat_key GLOB '[a-z0-9_]*' AND length(stat_key) BETWEEN 1 AND 24),
    value        INTEGER NOT NULL CHECK (value BETWEEN 1 AND 20),
    updated_at   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    UNIQUE (character_id, stat_key)
);

CREATE TABLE inventory_item (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    campaign_id  INTEGER NOT NULL REFERENCES campaign (id) ON DELETE CASCADE,
    character_id INTEGER REFERENCES character (id) ON DELETE CASCADE,
    name         TEXT NOT NULL,
    description  TEXT NOT NULL DEFAULT '',
    quantity     INTEGER NOT NULL DEFAULT 1 CHECK (quantity > 0),
    created_at   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    CHECK (length(trim(name)) > 0)
);

-- NULL character_id = campaign-shared item; SQLite does not dedupe NULLs in
-- UNIQUE, so the service layer enforces uniqueness for shared items too.
CREATE UNIQUE INDEX idx_inventory_owned ON inventory_item (character_id, name COLLATE NOCASE)
    WHERE character_id IS NOT NULL;
CREATE INDEX idx_inventory_campaign ON inventory_item (campaign_id);

CREATE TABLE dice_log (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    campaign_id INTEGER NOT NULL REFERENCES campaign (id) ON DELETE CASCADE,
    turn_id     TEXT,
    expression  TEXT NOT NULL,
    rolls       TEXT NOT NULL,  -- JSON: full list of die results
    kept        TEXT NOT NULL,  -- JSON: subset kept after kh/kl
    modifier    INTEGER NOT NULL DEFAULT 0,
    total       INTEGER NOT NULL,
    reason      TEXT NOT NULL DEFAULT '',
    created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE INDEX idx_dice_log_campaign ON dice_log (campaign_id, id DESC);

CREATE TABLE state_change (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    campaign_id INTEGER NOT NULL REFERENCES campaign (id) ON DELETE CASCADE,
    payload     TEXT NOT NULL,  -- JSON change object (validated on apply)
    status      TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'applied', 'rejected')),
    source      TEXT NOT NULL DEFAULT 'suggestion' CHECK (source IN ('suggestion', 'manual')),
    created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    applied_at  TEXT
);

CREATE INDEX idx_state_change_campaign ON state_change (campaign_id, status);

-- 0003: characters, per-character knowledge, and campaign cast (Phase 3)
-- Knowledge belongs to a character, never to a campaign: what Vex learned is
-- only ever rendered into Vex's persona. Campaigns *reference* characters.

CREATE TABLE character (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    name            TEXT NOT NULL UNIQUE COLLATE NOCASE,
    role            TEXT NOT NULL DEFAULT 'npc' CHECK (role IN ('player', 'npc', 'companion')),
    appearance      TEXT NOT NULL DEFAULT '',
    personality     TEXT NOT NULL DEFAULT '',
    background      TEXT NOT NULL DEFAULT '',
    motivations     TEXT NOT NULL DEFAULT '',
    fears           TEXT NOT NULL DEFAULT '',
    goals           TEXT NOT NULL DEFAULT '',
    speech          TEXT NOT NULL DEFAULT '',
    emotional_state TEXT NOT NULL DEFAULT '',
    created_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    CHECK (length(trim(name)) > 0)
);

CREATE TABLE character_knowledge (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    character_id INTEGER NOT NULL REFERENCES character (id) ON DELETE CASCADE,
    fact         TEXT NOT NULL,
    source       TEXT NOT NULL DEFAULT 'manual',
    learned_at   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    UNIQUE (character_id, fact),
    CHECK (length(trim(fact)) > 0)
);

CREATE INDEX idx_knowledge_character ON character_knowledge (character_id);

CREATE TABLE campaign_character (
    campaign_id  INTEGER NOT NULL REFERENCES campaign (id) ON DELETE CASCADE,
    character_id INTEGER NOT NULL REFERENCES character (id) ON DELETE CASCADE,
    added_at     TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    PRIMARY KEY (campaign_id, character_id)
);

CREATE INDEX idx_campaign_character_character ON campaign_character (character_id);

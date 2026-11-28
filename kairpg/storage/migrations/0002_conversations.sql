-- 0002: conversations and messages (Phase 2 storytelling)
-- Messages are committed only for completed turns; a turn is identified by
-- turn_id so a retried commit can never duplicate the assistant's reply.

CREATE TABLE conversation (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    campaign_id INTEGER NOT NULL REFERENCES campaign (id) ON DELETE CASCADE,
    title       TEXT NOT NULL DEFAULT 'Main story',
    created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE INDEX idx_conversation_campaign ON conversation (campaign_id);

CREATE TABLE message (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id INTEGER NOT NULL REFERENCES conversation (id) ON DELETE CASCADE,
    turn_id         TEXT,
    role            TEXT NOT NULL CHECK (role IN ('user', 'assistant', 'system')),
    content         TEXT NOT NULL,
    style           TEXT,
    created_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE INDEX idx_message_conversation_order ON message (conversation_id, id);

-- At most one committed assistant message per turn: retries are idempotent.
CREATE UNIQUE INDEX idx_message_turn_assistant
    ON message (turn_id) WHERE role = 'assistant' AND turn_id IS NOT NULL;

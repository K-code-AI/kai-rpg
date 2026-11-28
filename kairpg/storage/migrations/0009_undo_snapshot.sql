-- 0009: one-shot revert support. One snapshot per campaign, replaced at the
-- start of every player turn and consumed (deleted) by a revert — reverting
-- twice in succession is impossible by design.
CREATE TABLE undo_snapshot (
    campaign_id INTEGER PRIMARY KEY REFERENCES campaign (id) ON DELETE CASCADE,
    payload     TEXT NOT NULL,  -- JSON: message/memory/dice high-water ids + stats + items
    created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

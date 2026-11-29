-- Scenario library: saved generator configs (+ any generated result) so a
-- carefully dialled-in scenario can seed future stories.
CREATE TABLE saved_scenario (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    config TEXT NOT NULL,      -- JSON dict of ScenarioConfig fields
    scenario TEXT NOT NULL DEFAULT '',  -- JSON of a generated Scenario, or ''
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);

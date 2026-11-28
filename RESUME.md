# RESUME.md — Kai-RPG working state

_Last updated: 2026-11-28 — **Phase 8 complete**._

## Current status

**Phases 0–7: DONE** (research, foundation, storytelling, characters, memory,
worlds, mechanics, simulation — see sections below). **Phase 8 (Campaign
management): DONE.** One campaign exports to a single portable JSON document
(`schema_version: 1`): campaign, assigned world with entries, conversations
and messages, cast characters with knowledge, memories, stats/inventory/dice
log/state changes, sim clock and events. Import validates the whole document
with Pydantic, then writes it in ONE transaction (all or nothing) with id
re-mapping: campaign/world name collisions abort with a clear message
(never overwrite), characters are reused by name (persona never replaced,
knowledge facts deduped), assistant turn ids are prefixed `impN-` to respect
the global idempotency index, and `memory.source_turn_id` references are
remapped to follow. Export/Import buttons in the campaign panel; import shows
a content-preview dialog where the name can be adjusted before commit.
312 unit tests + 14 live tests pass.
Repo: <https://github.com/K-code-AI/kai-rpg> (`main`), **GPL-3.0-or-later**.

## Phase 8 implementation notes

- `core/portable.py`: Pydantic document models (`CampaignDocument` +
  per-section rows, `extra="ignore"` for forward-compat; unknown
  `schema_version` rejected with a clear message).
  `export_campaign(conn, cid)` reads plain SQL rows; cross-table links use
  character NAMES, `_ref`/`memory_ref` for memory ids (Pydantic alias, since
  leading-underscore fields are private attrs). `write_document` /
  `load_document` for the file boundary.
- `import_campaign(conn, doc, new_name=)`: one `transaction(conn)`; FK order
  world → campaign → conversations/messages → characters → knowledge/cast →
  memories → mechanics → simulation. Collisions: campaign name →
  `ImportCollision`; world name (NOCASE) → `ImportCollision`; nothing partial
  survives a rollback. Characters: existing name reused as-is (no persona
  overwrite), `INSERT OR IGNORE` knowledge. Assistant `turn_id` →
  `imp{campaign_id}-{old}` (global unique index), remapped into
  `memory.source_turn_id`. Stats upsert on conflict; owned items matched by
  (character, name) — mirroring the campaign-agnostic partial index — shared
  items per campaign.
- Round-trip: export → import into fresh DB → export compares equal after
  stripping timestamps and the `impN-` prefix (`strip_volatile`).
- UI: Export/Import buttons; `dialogs/campaign_io.py` `ImportPreviewDialog`
  (content counts + editable name); `MainWindow(connection=conn)` for the
  portable module; import selects the new campaign and reports counts in
  the status bar.
- Tests: +17 unit (`test_portable.py`: shape, round-trip, file round-trip,
  collisions incl. partial-rollback check, character reuse + knowledge
  dedupe, validation garbage; `test_campaign_io_ui.py`: mocked file dialogs
  through the real window) → 312 unit total; live count unchanged (no AI in
  this phase) → 14.

## Phase 7 implementation notes
## Phase 7 implementation notes

- Migration `0007_simulation.sql`: (a) `memory` rebuilt to extend the source
  CHECK with `'simulation'` — SQLite cannot ALTER a CHECK, so: create
  `memory_new`, copy with rowids preserved (external-content FTS5 stays
  valid!), drop, rename, recreate the two indexes and three triggers; safe
  because nothing references memory by FK. Verified by upgrading a real v6
  DB with data (rowids, FTS insert/update/delete after rebuild).
  (b) `sim_clock` (campaign PK, `story_time` ISO `YYYY-MM-DDTHH:MM`,
  tick_minutes 1..1440, tick_interval_seconds ≥30, enabled, last_tick_at UTC,
  tick_count) and `sim_event` (tick, text ≤240 CHECK, importance 1–5,
  pending/applied/rejected, memory_id FK ON DELETE SET NULL).
- `engines/simulation/engine.py` — pure logic: `parse/format/advance_story_time`
  (cross-day/month/year), `is_due` (enabled + real interval since last tick;
  never-ticked → due; corrupt stamp → due, never stuck), strict `TICK_SCHEMA`
  (events ≤3), Pydantic `EventDraft/EventList`, `parse_events` (fence-tolerant,
  drops blanks, caps count), `build_tick_messages` (campaign, story time,
  world block, cast, recent events "do not repeat", last story lines).
- `engines/simulation/service.py`: `SimulationService` — clock
  get-or-create (60 story-min / 300 real-sec / disabled),
  `get_clock_if_exists` (timer must not seed clocks), validated `configure`,
  `approve` → `MemoryService.add(kind=event, source=simulation)` + resolve
  with memory_id, `reject`; status-guarded resolve forbids double decisions.
  `TickRunner.tick` — one strict-schema call, one retry with feedback,
  stores ONLY pending rows, and advances the clock **only on full success**.
- `engines/simulation/scheduler.py`: `TurnSlot` (Condition-based):
  ticks may only `try_acquire` (skip if busy); story turns `acquire`
  (blocking — the human always gets through); `release` notifies waiters.
  `_GenerationWorker` acquires around `run_turn` and releases in `finally`.
- MainWindow: Sim button + `open_sim`; QTimer (config
  `[simulation] check_seconds`, default 60) → `_maybe_auto_tick`: selected
  campaign + due clock + `try_acquire` else skip; the tick worker releases
  the slot in its own `finally` and reports to the status bar.
- `dialogs/simulation.py`: `SimulationDialog` — clock line (story time,
  tick #, due), enable/step/interval save, set story time, Tick now (worker),
  pending list with Approve-into-memory / Reject, recent history with
  [applied]/[rejected] tags.
- `config.py`: `SimulationConfig(check_seconds=60, max_output_tokens=500)`.
  `engines/memory/model.py`: SOURCES += `"simulation"`.
- Tests: +32 unit (`test_simulation_engine.py` incl. year-crossing math and
  due-check edges, `test_simulation.py` incl. TurnSlot exclusion/blocking with
  real threads, `test_simulation_ui.py`), live `test_simulation_live.py`
  (real tick → valid pending, clock advanced exactly one step; approve →
  source-simulation memory) → 295 unit + 14 live.

## Phase 6 implementation notes
## Phase 6 implementation notes

- Migration `0006_mechanics.sql`: `character_stat` (stat_key CHECK
  `GLOB '[a-z0-9_]*'` len 1–24, value CHECK 1–20, UNIQUE (character_id,
  stat_key)), `inventory_item` (quantity CHECK >0; **partial** unique index
  `(character_id, name COLLATE NOCASE) WHERE character_id IS NOT NULL` —
  UNIQUE never dedupes NULLs, so campaign-shared items are guarded in the
  service), `dice_log` (expression, rolls/kept JSON, modifier, total,
  reason), `state_change` (payload JSON, pending/applied/rejected,
  source suggestion/manual, applied_at).
- `engines/mechanics/dice.py`: regex parser only — **no eval anywhere**.
  Accepts `d20`, `2d20+5`, `4d6kh3`, `4d6kl1` (+spaces/case); bounds
  dice ≤100, faces 2–1000, |mod| ≤1000, keep 1–count. Frozen
  `DiceRoll(rolls, kept, modifier)` with `.total`/`.describe()`;
  `roll(expr, rng)` takes a seeded `random.Random` for deterministic tests.
  44 exhaustive unit tests.
- `MechanicsRepository`: stat upsert/get/remove; item CRUD + `find_item`
  (owner-aware, NOCASE); dice log; `resolve_state_change` updates **only
  while status='pending'** (`WHERE … AND status='pending'`) so double
  apply/reject is impossible.
- `DiceService`: rolls via the parser and persists every roll; `history`.
- `MechanicsService`: `validate_stat_key`; set/adjust stats with 1–20
  bounds (adjust refuses out-of-range results); `add_item` duplicate guard
  per owner; `change_quantity` deletes the row when quantity drops below 1.
- `engines/mechanics/changes.py`: Pydantic `Change` (op Literal of
  stat_set/stat_delta/item_add/item_remove/item_quantity, target, key,
  amount) + strict json_schema + `parse_changes` (tolerates code fences).
  `StateChangeService.apply_pending` re-validates the stored payload and
  routes **every** mutation through `MechanicsService`; a failed apply
  (unknown target, out-of-range stat) leaves the row pending for fixing.
- `engines/mechanics/suggest.py`: `StateChangeSuggester` — same contract as
  `MemoryExtractor`: strict json_schema, Pydantic, one retry with feedback,
  stores ONLY `pending` rows, never applies. Raises after two bad replies;
  story turns are never blocked by it.
- UI: dice input + result label under the story input (rolls are
  synchronous pure Python); `dialogs/state_changes.py` `StateChangeDialog`
  (pending list tagged [AI]/[you], Ask-the-AI worker, Apply/Reject, manual
  Queue row); campaign panel "Rules" button.
- `story_pane.py` invariant fix: committed/cancelled/failed slots now update
  content **before** flipping the idle state, so anything observing the
  idle buttons sees a consistent view (this killed a real test race).
- Tests: +76 unit (`test_dice.py`, `test_mechanics.py`,
  `test_mechanics_suggest.py`, `test_mechanics_ui.py`) → 263 total; live
  `test_mechanics_live.py` (real model proposes valid pending changes;
  apply works end-to-end; nothing auto-applied) → 13 live total.

## Phase 5 implementation notes

- Migration `0005_worlds.sql`: `world` (name COLLATE NOCASE UNIQUE — note the
  collation MUST precede UNIQUE in SQLite), `world_entry` (kind CHECK in
  location/item/faction/concept/lore; UNIQUE (world_id, name COLLATE NOCASE) —
  name unique per world regardless of kind; summary+details) + external-content
  FTS5 `world_entry_fts` (name, summary) with ai/ad/au triggers.
  `ALTER TABLE campaign ADD COLUMN world_id INTEGER REFERENCES world(id)
  ON DELETE SET NULL`.
- `storage/repositories.py`: `WorldRepository` (world + entry CRUD,
  `search_entries` via bm25) and `CampaignRepository.set_world`.
- `engines/world/model.py`: `World`, `WorldEntry` frozen dataclasses;
  `ENTRY_KINDS`.
- `engines/world/service.py`: `WorldService` — validated CRUD; world name rules
  like campaigns; entry kind normalized lowercase; duplicate world/entry names
  → domain errors; `search_entries`.
- `core/campaigns.py`: `Campaign.world_id` (from_row reads it);
  `assign_world(id, world_id|None)` — FK guarantees existence; deleting the
  world nulls it back out.
- `engines/world/prompt.py`: `build_world_block(worlds, campaigns, cid,
  player_text, max_tokens)` → "WORLD — name (genre; tone: X)" + description +
  "Lore:" list, FTS-matched entries ordered first, budgeted at max_tokens*4
  chars. `make_world_provider(worlds, campaigns, max_tokens)` →
  `Callable[[campaign_id, player_text], str]`.
- `core/story.py`: `StoryService(..., world_provider=)`; `build_prompt` gained
  `world_block`; system prompt order is cast_block → world_block → recall_block.
- `interface/dialogs/world.py`: `WorldDialog` (world combo, New/Edit/Delete,
  assign/clear-to-campaign, entry list + New/Edit/Delete) and
  `EntryEditorDialog` (kind combo, name, summary, details). `main_window.py`:
  World button + `open_world`; stores `worlds`.
- `config.py`: `WorldConfig(max_tokens=400)` from `[world]`.
- Tests: `test_worlds.py`, `test_world_prompt.py` (incl. three-block ordering
  cast<world<memory and per-world isolation), `test_world_ui.py`, config test.
  Live: `test_world_live.py` (real turn reflects a lore entry's meaning).

## Phase 4 implementation notes

- Migration `0004_memories.sql`: `memory` (campaign_id, character_id nullable =
  campaign-wide, kind fact/event/summary, importance 1–5, status
  pending/accepted/rejected, pinned, source manual/extraction/summary,
  source_turn_id) + external-content **FTS5** `memory_fts`
  (tokenize='porter unicode61') synced by AFTER INSERT/UPDATE(OF content)/DELETE
  triggers. Character/campaign deletes cascade.
- `storage/repositories.py`: `MemoryRepository` + module-level `fts_query()`
  (splits words, drops stopwords/<3 chars, quotes+escapes each, joins OR — so
  free text can never break MATCH syntax). `search()` joins FTS→memory,
  filters campaign + status, orders by `bm25()` then importance.
- `engines/memory/service.py`: `MemoryService.add` (validates content length,
  kind/status/source/importance, FK via IntegrityError), `resolve(id, accept=)`
  is the ONLY way out of pending, `pin`, `remove`, `search`, `pending`.
- `engines/memory/extraction.py`: `MemoryExtractor.extract` builds a transcript
  from recent history, calls `provider.chat(..., response_format=json_schema
  strict)`, parses (tolerates ```fences), validates with Pydantic
  (`CandidateMemory`/`CandidateList`), retries ONCE with feedback on
  ValueError/ValidationError, raises `ExtractionError` after 2 failures (never
  blocks the story turn). `_store` dedupes casefold vs existing, maps character
  names via cast (unknown → campaign scope, NEVER a wrong person), stores
  `status='pending', source='extraction'`, caps at `max_memories`.
- `engines/memory/recall.py`: `build_recall_block` → campaign "MEMORY — accepted
  canon" section + per-cast-character "What X remembers (private…)" sections;
  `_ordered` = pinned, then search hits (bm25), then rest by importance;
  budgeted at `max_tokens*4` chars. Personal memories only render for cast
  members and only under their own header → isolation.
  `make_recall_provider(memories, characters, max_tokens)` →
  `Callable[[campaign_id, player_text], str]`.
- `core/story.py`: `StoryService(..., recall_provider=)`; `build_prompt` gained
  `recall_block` appended to the system prompt (budgeted) alongside `cast_block`.
- `interface/dialogs/memories.py`: `MemoriesDialog` (+ `_ExtractWorker`
  QRunnable) — pending queue Accept/Reject, Extract on worker with status
  label, canon list Pin/Delete, manual add with scope combo (Campaign-wide +
  cast) and importance combo. `main_window.py` gained a "Memories" button and
  now stores `conversations` to hand to the dialog.
- `config.py`: `MemoryConfig(recall_max_tokens=500, extract_turns=8,
  extract_max_memories=6)` parsed from `[memory]` via `_positive_int`.
- `ChatResult` uses `.text` (not `.content`) — extraction reads `result.text`.
- Tests: `test_memories.py` (service/FTS/reindex-on-update/cascades/persistence),
  `test_memory_extraction.py` (pending+resolved char, unknown-name fallback,
  retry-once, two-fail-raises-no-store, invalid importance, fenced JSON,
  casefold dedupe, cap, strict-schema requested), `test_memory_recall.py`
  (sections, pending-never-recalled, cast scoping, cross-character isolation,
  pinned-first, budget truncate, story-turn prompt capture, bm25 ordering),
  `test_memory_ui.py` (manual add, accept flow, pin/delete, extract worker,
  failure status, scope combo). Live: `test_memory_live.py`.

## Phase 3 implementation notes

- Migration `0003_characters.sql`: `character` (name UNIQUE **COLLATE
  NOCASE**, role CHECK in player/npc/companion), `character_knowledge`
  (UNIQUE (character_id, fact), CASCADE), `campaign_character` (join table,
  CASCADE both sides). Deleting a character cleans knowledge + cast links.
- `engines/character/model.py`: frozen `Character` + `KnowledgeFact` dataclasses.
- `engines/character/service.py`: `CharacterService` — validated create/update
  (name rules like campaigns; role normalized lowercase; persona fields
  stripped), duplicate → `DuplicateCharacterName`, `add_knowledge` idempotent
  per fact, `knowledge_for(cid)` returns ONLY that character's facts,
  `cast_for(campaign_id)`.
- `engines/character/persona.py`: `persona_block` (fields + "Knows: …"),
  `cast_block` ("" for empty cast), `make_cast_provider(service)` →
  `Callable[[campaign_id], str]` used by StoryService. Isolation holds at the
  prompt edge because each block embeds only its own `knowledge_for` output.
- `core/story.py`: `StoryService(..., cast_provider=...)` — injected callable
  keeps core decoupled from the character engine; cast block goes into
  `build_prompt(cast_block=...)` and is part of the system prompt (budgeted).
- `interface/dialogs/character_editor.py`: full sheet editor + knowledge list;
  `_commit` syncs knowledge (adds new, removes deleted) and handles duplicate
  names via warning. `main_window.py`: right-side Cast panel (New / Add
  existing / Edit / Remove-from-cast; Remove never deletes the character).
- Tests (+34): CRUD/validation/persistence, knowledge isolation incl.
  prompt-section leakage assertions, story-turn cast embedding via MockProvider
  call capture, editor dialog offscreen, roster actions, 1 live test where the
  real model introduces the cast character by name.

## Phase 2 implementation notes

- Migration `0002_conversations.sql`: `conversation` (1 per campaign) +
  `message` (role/content/style/turn_id). Partial unique index on
  `(turn_id) WHERE role='assistant'` makes the commit idempotent.
- `kairpg/engines/narrative/styles.py`: `NarrativeStyle` registry, ids
  novel/roleplay/cinematic/minimal/rpg; all share the "never narrate the
  player" guardrail. `context.py`: `build_prompt(style, history, text,
  max_prompt_tokens, cast_block="")` keeps newest turns, always keeps system +
  current; char/4 token heuristic (tokenizer is a later upgrade).
- `kairpg/core/story.py`: `ConversationService` (one write lock; `commit_turn`
  raises `TurnAlreadyCommitted` on a seen `turn_id`), `StoryService.run_turn`
  generator yielding `StoryDelta`/`TurnCommitted`/`TurnCancelled`; nothing is
  written until a turn completes; cancel/error/failure commit nothing; empty
  reply → `EmptyGenerationError` (hints at `max_output_tokens`).
- `kairpg/interface/story_pane.py`: `StoryPane` + `_GenerationWorker`
  (QRunnable). Stop sets a `threading.Event`; on cancel/failure the player's
  text is restored for a one-key retry. Provider is re-resolved per turn via a
  factory (`main.make_story_factory`) so a Strata model switch just works.
- Config gained `[story] style` and `[budgets] max_prompt_tokens,
  max_output_tokens` (positive-int validated, falls back to defaults).
- `db.open_database` now uses `check_same_thread=False` (worker commits off the
  UI thread; all writes serialize on the ConversationService lock, WAL keeps
  reads concurrent).

## Phase 1 notes (condensed)

Config/logging/storage/campaign service, discovery + `Provider`/`StrataProvider`
/`MockProvider`, Qt main window with campaign CRUD and a background Strata
status worker. See git history and earlier sections.

## Historical status (Phase 1) — superseded



## Verified environment facts

- Host `k-gentoo`, Gentoo, Wayland session, kernel 6.18.60-dist-bin, x86_64.
- **Python 3.14.10** (system; no system pip — **uv** at `~/.local/bin/uv`).
- Project venv `kai-rpg/.venv` (3.14) with verified: **PySide6 6.12.0** (Qt 6.12,
  offscreen QApplication runs, all `.so` deps incl. `libqwayland.so` resolve),
  **pydantic 2.14.4**, **pytest 9.2.0**, **httpx 0.29.0**, **jsonschema**.
- `sqlite3` stdlib: SQLite **3.53.4 with FTS5**; extension loading unavailable.
- Hardware: RTX 5070 12 GB, i5-12600KF, 126 GB RAM. The loaded model holds ~109 GB
  during the build phase (it also drives this dev session); the user plans to load a
  **smaller model for everyday play after the build**, so RAM headroom returns then.
- **Strata 0.2.13** (AppImage, <https://github.com/Niko1221/Strata>) running;
  engine component 0.1.69-cuda13. HTTP API on loopback; port/key/model are
  per-launch — always discovered at runtime, never hardcoded.

## Strata audit — headline results (full detail: STRATA_AUDIT.md)

- Works (live-verified): OpenAI Chat Completions (stream + non-stream), OpenAI
  Responses, Anthropic Messages, `/v1/models`, `/health`, `/status`, `/slots`,
  `/props`; SSE streaming with separate `reasoning_content`; strict `json_schema`
  structured output; multi-stop; clean cancellation via client disconnect; two
  concurrent requests (serialized on one slot).
- Limits: structured output is prompt+validate (no grammar decoding) → failures are
  errors we must retry/handle; reasoning tokens consume `max_tokens` (budget them);
  no image generation on this install; ready-file/port/key are per-launch; Strata
  Desktop owns the server lifecycle — we never call `/load`, `/unload`, or the
  management IPC.
- Discovery gotcha solved: multiple `native-instances/*.json` share the port with
  different keys → probe candidate keys against `/v1/models` until 200.

## Tests performed

- Unit suite: **50 passed** (config, migrations incl. atomic rollback + backup
  content, campaign service/repo, discovery incl. multi-key probing and dead-pid
  handling, SSE parsing, provider stream aggregation + cancellation, mock
  provider, Qt window offscreen incl. dialogs and persistence across window
  recreation).
- Live suite `tests/integration/test_strata_live.py`: **6 passed** against the
  real server (health, models, completion, stream, structured, cancel-safe).
- Offscreen launch check: real `MainWindow` shows, lists a campaign, and the
  background status worker reports the live Strata model + context
  (`Strata: <served-model> · 256k ctx`).

## Important architectural decisions (so far)

1. **Provider**: httpx + OpenAI Chat Completions over loopback with bearer auth;
   discovery via ready-file → instance configs → health/model probe; config
   override for base_url/key/model. Read-only on Strata state files.
2. **State ownership**: Python owns all game state and dice; AI output is data
   that must pass validation before commit (one transaction per turn planned).
3. **Storage**: SQLite (WAL) as sole source of truth; FTS5 for retrieval;
   numbered SQL migrations + `PRAGMA user_version`; no vector DB. Backups via
   the SQLite online-backup API before any schema upgrade.
4. **Stack**: Python 3.14 + PySide6 in a uv-managed venv; deps kept to
   PySide6/pydantic/httpx/jsonschema (+pytest).
5. **Concurrency**: UI thread never blocks on network I/O (status checks run on
   QThreadPool; Phase 2 streaming will follow the same rule).
6. Import direction fixed and enforced by the code: interface → core → storage;
   `storage` returns plain dicts and never imports `core`; `ai` is independent.
7. **The model is swappable — build against the Strata API only.** The machine
   hosts one model at a time (the build model also drives the dev session), so no
   live A/B of alternative models is possible during development; the user changes
   models in Strata at will. Consequences: model id never hardcoded (always from
   discovery, non-alias preferred); per-purpose token budgets in config, not
   code; a model switch mid-project is just a reconnect. Candidates noted:
   Qwen3.6-35B-A3B (fit rules cite a 5070 calibration; ~3B active),
   Inkling-2-Mini SQ-15; Hy4-Flash parked.

## Phase 1 implementation notes

- `kairpg/config.py` — TOML via stdlib `tomllib` (app never writes it), XDG
  paths, optional `[strata]` overrides (`base_url`/`api_key`/`model`).
- `kairpg/logging_setup.py` — rotating file `kai.log` (1 MB × 3) under the data
  dir; console at WARNING (INFO with `--verbose`).
- `kairpg/storage/db.py` — WAL, foreign keys ON, busy timeout; autocommit
  connection + explicit `transaction()` helper; migrations are
  `NNNN_name.sql`, applied one per transaction with rollback on failure,
  tracked in `PRAGMA user_version`; sequential-4-digit validation; online
  backup before upgrading an existing DB.
- `kairpg/storage/repositories.py` — `CampaignRepository` returning row dicts.
- `kairpg/core/campaigns.py` — `Campaign` model, name validation (non-empty,
  ≤120 chars, no control chars), domain errors
  (`InvalidCampaignName`/`DuplicateCampaignName`/`CampaignNotFound`).
- `kairpg/ai/discovery.py` — ready-file → candidate-key probe → `/v1/models`;
  env overrides `KAI_STRATA_STATE_DIR` / `KAI_STRATA_INSTANCES_DIR` for tests.
- `kairpg/ai/provider.py` — `Provider` protocol; `StrataProvider` (SSE,
  content/reasoning separation, usage, generator-close cancellation);
  `MockProvider` (scripted replies, recorded calls).
- `kairpg/interface/` — main window (campaign list, New/Rename/Delete with
  dialogs, details pane, status-bar Strata label + Re-check button on a
  QThreadPool worker); entry points `python -m kairpg` and `kai-rpg`.
- Run: `uv pip install --python .venv/bin/python -e .` then `kai-rpg`
  (flags: `--config`, `--verbose`, `--offline`).

## Known problems / watch-outs

- The shared model is the same server driving the user's interactive Strata
  chat → kai-rpg queues behind it; background jobs must be polite (`/status`).
- Reasoning model: with small `max_tokens` you get empty `content`
  (`finish_reason: length`). Every prompt needs a reasoning-aware budget.
- Port/key rotate across Strata restarts; discovery handles it, hardcoding
  would not.
- Live tests take ~20 s–2 min depending on engine warmth.
- No system pip on Gentoo: document `uv` workflow.

## Next tasks (Phase 9 — UI polish)

1. Keyboard-first: Ctrl+N new campaign, Ctrl+F focus input, Ctrl+E export,
   Ctrl+I import, shortcuts for dialogs; tooltips audit.
2. Status surfaces: pending-count badges on Memories/Rules/Sim buttons so
   review queues are visible without opening them.
3. Story pane niceties: auto-scroll only when already at bottom, turn
   separators, dice result history popup from the dice log.
4. Menu bar (File/View/Help) wrapping the same actions; About dialog with
   the GPL notice and the Strata link.
5. Sweep: window geometry persistence (QSettings), Wayland-friendly colors.
6. Tests: offscreen coverage for new interactions; final full-suite + live
   pass.

Core rule reminder: polish must not bypass the human-gated queues.

## How to resume work here

```bash
cd ~/Project/kai-rpg
cat RESUME.md ARCHITECTURE.md STRATA_AUDIT.md
.venv/bin/pytest                                   # 312 unit tests
KAI_LIVE=1 .venv/bin/pytest tests/integration      # 14 live tests; needs Strata
QT_QPA_PLATFORM=offscreen .venv/bin/python -m kairpg --offline   # headless smoke
kai-rpg                                            # the real thing (Wayland)
git status && git log --oneline                    # commits pushed to origin/main
```

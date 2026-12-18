# RESUME.md — Kai-RPG working state

_Last updated: 2026-12-18 — **Endpoint-generic AI layer: the Strata dependency
is gone; any OpenAI- or Anthropic-compatible endpoint works.**_

## Endpoint-generic AI round notes (2026-12-18)

- `ai/discovery.py` (Strata ready-file/instance probing) is **deleted**. New
  `ai/connection.py`: `AIConnection` + `resolve(config)` — precedence
  `[ai]` config → `KAI_AI_PROVIDER/BASE_URL/API_KEY/MODEL` env →
  `ANTHROPIC_API_KEY`/`OPENAI_API_KEY` (which also hint the provider) →
  defaults. Custom base_url with no model probes `/v1/models` and takes the
  first served model; default base_urls get sensible defaults
  (gpt-4o-mini / claude-sonnet-4-5). `make_provider()` dispatches.
- `ai/provider.py`: `StrataProvider` → **`OpenAIProvider`** (generic Chat
  Completions; paths `/chat/completions`, `/models`) + new
  **`AnthropicProvider`** (Messages API `/v1/messages`, `x-api-key` +
  `anthropic-version` headers; system messages split out; `stop_sequences`;
  SSE `content_block_delta` text/thinking/input_json mapping; stop_reason
  → finish_reason). Structured output: json_schema → forced tool call, its
  JSON input surfaced as reply text so every engine's parser works unchanged.
- `config.py`: `[strata]` → **`[ai]`** (provider/base_url/api_key/model,
  provider validated); legacy `[strata]` table still parses as OpenAI
  overrides. `StrataOverrides` → `AIConfig`.
- UI: status bar "AI: <model>", "Re-check AI" (F5), About lists
  OpenAI/Anthropic-compatible backends; dialog queue labels reworded;
  generator errors say "configure [ai] in config.toml".
- Tests: `test_discovery.py` → `test_connection.py`; `test_provider.py`
  covers both families (reasoning split, tool-JSON structured, system
  split); live `test_strata_live.py` → `test_ai_live.py` (provider-level,
  works for either family); other live fixtures use
  `make_provider(resolve(Config(ai=AIConfig())))`. **410 unit + 16 live.**
- Docs: README rewritten (endpoint table + examples), ARCHITECTURE §7
  rewritten, STRATA_AUDIT.md marked historical, pyproject description.
- venv note: `.venv` shebangs broke when the project moved; recreated with
  `uv venv .venv --python 3.14` + `uv pip install -e ".[dev]"`.

## Current status

**Phases 0–9: DONE** (see sections below). **Phase 10 (Campaign Creator):
DONE.** The app now opens on a **home screen** (New / Load / Import / Export
/ Campaign). New Campaign runs a **wizard**: name + one of five narrative
styles (Novel/Roleplay/Cinematic/Minimal/RPG, each described) that is
**locked to the campaign forever** (migration 0008 `campaign.style`), a
starting **scenario** (three authored presets, an AI-generated one from a
one-line brief via strict json_schema, or blank), and an optional cast
tweak. A fresh campaign gets the **AI opening turn** (assistant-only
message introducing the world). After each turn the player sees **two
suggested actions** (chips; clicking sends that text) — config
`[story] suggestions`. The **cast becomes a journal** once the story has
messages: add/remove lock, edit stays. **Memory is autonomous**: extraction
runs in the background after each turn and auto-accepts (`[memory]
auto_extract/auto_accept`, default on) — the player just plays; the
Memories dialog remains for inspection/deletion. **State changes remain
human-gated** (explicit decision). Post-Phase-9 fixes: campaign panel is
one ⋯ menu with selection-aware enablement, View→Campaign Panel toggle
(Ctrl+B), Wayland log spam silenced via QT_LOGGING_RULES.
**Follow-up round:** state changes now auto-apply too
([mechanics] auto_apply) behind a **one-shot Undo** (migration 0009
undo_snapshot: snapshot before each player turn; revert deletes the
exchange + memories + dice + stat/item drift and consumes the snapshot,
so chaining is impossible), an **Edit campaign…** dialog (name/premise/
world; style locked) and a persisted **Dark Theme** toggle (View menu,
interface/theme.py, QSettings ui/dark_theme, follows system by default).
410 unit tests + 16 live tests pass (after the endpoint-generic round).
Repo: <https://github.com/K-code-AI/kai-rpg> (`main`), **GPL-3.0-or-later**.

## In-window tools round notes

- **No pop-ups for World/Scenario work.** ScenarioGeneratorDialog,
  WorldGeneratorDialog, WorldEditorDialog and both managers are plain
  QWidgets hosted as lazy pages in MainWindow._tool_page(attr, factory)
  (created once, reused, added to the stack). Navigation: Extra page →
  manager page → generator/editor page; every page has ◀ Back wired to
  on_back (managers refresh() on show). Managers keep a standalone
  fallback: without on_new/on_edit callbacks they embed their page in a
  QDialog wrapper (_embed) — used by old tests.
- ScenarioGeneratorDialog gained **load_row(row|None)** — one reusable
  page for New (reset to AI-decides) and Edit (prefill saved row);
  _save UPDATEs when _library_row is set. WorldEditorDialog gained
  load_world(world).
- LANDMINE: QMessageBox.information/question are C++ statics — a
  monkeypatched QDialog.exec does NOT intercept them; a fixture window
  missing scenario_library made open_scenario_manager pop "Unavailable"
  and hang the test. full_window now passes scenario_library.
- **Race set presets**: worldgen.RACE_PRESETS (Classic Fantasy, High
  Fantasy, Dark Fantasy, Horror, Urban Fantasy, Science Fiction,
  Post-Apocalyptic, Mythic & Divine, Beast & Fae only, Humans only).
  UI: "Race set" combo (— AI decides — / presets / Custom…); the
  checkbox grid + custom-race rows live in races_detail, visible only
  in Custom… mode. build_config maps the choice to races.
- 400 unit tests.

## Settings round notes

- Pages: 0 Home (**New Story / Load Story / Extra / Settings / Quit**),
  1 Extra, 2 Play, 3 Settings — tests assert home button order.
- **Extra is no longer in the menu bar** (menu titles: File/View/Help).
  Ctrl+Shift+S / Ctrl+Shift+W / Ctrl+G / Ctrl+I / Ctrl+E / Ctrl+Comma
  survive as window-level QActions (win.actions()) — menu test reads
  those, not an Extra menu.
- interface/story_style.py **StoryStyle** dataclass: per-element fonts
  (player/dialogue/narration/system: family/size/bold/italic/colour),
  background & accent ("" = follow theme), paragraph spacing, line
  height %, alignment (left/center/justify), ui_scale (app font),
  style_dialogue, separate_dialogue, auto_scroll. Persisted as JSON in
  QSettings "style/json". apply_to_app layers colors over the theme and
  scales the app font (base font captured in main.py via
  app.setProperty("kairpg_base_font", app.font()) BEFORE scaling).
  _on_theme_toggle re-applies style colors after apply_theme.
- StoryPane renders the transcript as **HTML** when a reading style is
  set (StoryStyle.render: escaped, per-element spans; quoted speech split
  out, indented when separate_dialogue) — setPlainText path kept for
  style=None. LANDMINE: set_reading_style must NOT be called set_style —
  set_style(style_id) is the narrative-style setter and _build_ui calls
  it with a str during construction. auto_scroll=False respected in
  reload_history and _on_delta via _follow_reading().
- interface/settings_page.py SettingsPage(on_save): element grid
  (QFontComboBox+size+B+I+ColorSwatch), canvas group, reading-behaviour
  checkboxes, live preview (render of _SAMPLE), Save persists + calls
  MainWindow._apply_reading_style (apply_to_app + story.set_reading_style).
- **Worldgen truncation bug fixed**: engines/scenario.py
  salvage_json() closes open strings/brackets and drops a dangling
  partial key; parse_json_reply() = extract_json then salvage. Both
  generators use it on the attempt-2 fallback; worldgen entries parse
  leniently (e.get, skip nameless). Defaults raised: world 5000 tokens,
  scenario 3000; new [generation] TOML section
  (scenario_max_tokens/world_max_tokens) → Config.generation, threaded
  through managers into both dialogs.
- **Races**: World Generator now has one "Races & Creatures" section —
  generic groups CREATURE_GROUPS (Wild Animals, Domesticated Animals,
  Monsters, Mythical creatures) PLUS every individual race as its own
  checkbox — TIERS REMOVED (worldgen.RACES is one flat ~70-entry roster
  spanning fantasy/fae/beast/aquatic/horror/divine/draconic/sci-fi),
  grid of 4 per row. Was: 4 whole-tier ticks + creatures combo.
  Custom races unchanged. brief_lines merges legacy creatures into the
  races line.
- **Collision guard**: picking a world in the Scenario Generator disables
  time_period + supernatural ("Defined by the selected world") and
  build_config forces them None; prompt adds an explicit precedence line
  (world outranks conflicting choices).
- 397 unit tests.

## Extra page round notes

- Pages: 0 Home (New/Load/Extra/Quit), 1 Extra (Scenario Management,
  World Management, Edit Story, Import, Export, ◀ Back), 2 Play.
  show_home/show_extra/show_play = 0/1/2 — tests assert these indices.
- dialogs/managers.py: ScenarioManagerDialog (list + New/Edit/Delete;
  Edit opens ScenarioGeneratorDialog(library_row=row) whose _save()
  UPDATEs the row — repo.update added), WorldManagerDialog (New/Edit/
  Delete; world delete cascades campaign.world_id → SET NULL).
- open_edit_hub is now EXTRA-only and UNLOCKED (CastManagerDialog
  started=False always) behind a QMessageBox.warning disclaimer — hub-
  opening tests MUST stub QMessageBox.warning or they hang on the modal.
- THEME STARTUP BUG: main.py called saved_choice()/apply_theme BEFORE
  setApplicationName/setOrganizationName; QSettings() resolves its file
  from those names, so startup read a different (empty) file than the
  toggle wrote → always light. Order: names first, then
  theme.apply_saved_theme(app).
- Menu bar: File = New/Open/Home/Quit; Extra = Scenario Management
  (Ctrl+Shift+S), World Management (Ctrl+Shift+W), Edit Story (Ctrl+G),
  Import (Ctrl+I), Export (Ctrl+E).
- 385 unit tests.

## Extra generators round notes

- Migration 0010 `saved_scenario(name UNIQUE, config JSON, scenario JSON)`.
  Repo ScenarioLibraryRepository; serialization helpers in
  engines/scenario.py (scenario_to/from_json, config_to/from_json).
- THE GENERATION BUG: strict json_schema made the local model return an
  EMPTY completion (tokens spent on reasoning) → EOF json error → both
  attempts failed → wizard silently kept the shown preset. Fix pattern
  (scenario + worldgen): bigger max_tokens, attempt 2 drops
  response_format and parses via extract_json() (brace-matching,
  fence/chatter tolerant), errors state the last failure.
- `engines/scenario.ScenarioConfig` / `engines/worldgen.WorldConfig`:
  frozen dataclasses, None = AI decides; brief_lines() renders explicit
  choices as REQUIREMENTS for the prompt. Race tiers in
  worldgen.RACE_TIERS; CustomRace(name, description).
- UI kit interface/dialogs/generator_common.py: ConfigField (AI-decides
  combo + options + Custom… line edit + 🎲 reroll + lock checkbox),
  collapsible Section with "roll unlocked", GeneratorWorker (pool
  callable → done/failed), ConfigFieldsMixin (values via build_config).
- Dialogs: scenario_generator.py, world_generator.py (+ world_editor.py
  for saved-world entries). MainWindow.open_*_generator open them;
  `scenario_library` ctor param wired in main.py.
- Hub "World (select)…" → select_world_for_story() pure assign
  (assign_world). Wizard: no AI generate row anymore;
  "Load saved scenario…" inserts a row at len(PRESETS) (insertItem —
  addItem overwrote the blank row in the first attempt).
- Test traps hit: isVisible() False on never-shown widgets (use
  isHidden()); FakeWizard signatures must track NewCampaignWizard ctor
  kwargs (library=).
- 382 unit tests.

## Play-view restructure notes (user-driven)

- User-facing rename: Campaign → **Story** everywhere (home buttons,
  menus, wizard, dialogs). Internal code/DB keep `campaign`.
- Play view is bare: top bar (◀ Home + bold story title) + story pane +
  Cast & Journal panel with a SINGLE "Open" button → read-only
  CharacterEditorDialog(read_only=True) journal view. The campaign list
  panel is gone; MainWindow holds `self._current_id` and
  `_select_story()` directly (refresh_campaigns(select_id) API kept for
  tests).
- ALL editing lives behind the Edit Story hub (home button, File >
  Edit Story… Ctrl+G): dialogs/edit_hub.py EditStoryDialog is a dumb
  launcher list of (label, tooltip, callback, pending_count) built by
  MainWindow.open_edit_hub — details / cast / memories / world / rules /
  simulation / export / delete. CastManagerDialog: New/Add/Remove lock
  once story starts (journal rule), persona Edit stays open.
- BAD BUG FIXED: `_maybe_auto_tick` had `from ...engines...` (three dots)
  — ImportError from the QTimer every check_seconds since Phase 7.
  Regression test calls _maybe_auto_tick directly. Lesson: relative
  imports inside methods are not executed until the timer fires — unit
  tests must poke timer callbacks at least once.
- Patch lesson: `str.replace` on `self._extract_running = False` hit TWO
  sites and silently zeroed `_current_id` in _on_extraction_done. Grep
  occurrence count before blind-replacing short attribute lines.
- View > Cast Panel (Ctrl+B) toggles the right panel (_cast_panel).
- 369 unit tests.

## Autonomous-play round notes

- `core/undo.py UndoService`: capture(campaign_id) stores JSON
  (message/memory/dice high-water ids + cast stats + campaign items) in
  undo_snapshot (one row per campaign, replaced each turn). revert()
  deletes since, restores stats/items, DELETEs the snapshot row (one-shot
  by construction). StoryPane calls MainWindow._on_turn_started from
  send_message (openings don't capture); Undo button lives in the pane's
  control row, enabled via _refresh_undo (also gated on _extract_running
  so revert can't race the maintenance worker).
- Auto state changes: StateChangeSuggester.suggest_and_apply remembers
  max pending id, suggests, applies ONLY rows above it (manual queue
  untouched), catching (StateChangeError, MechanicsError) per row. Runs
  in the same _ExtractWorker pass as memory (signal now (stored,
  accepted, applied)).
- Theme: interface/theme.py apply_theme(app, dark) = Fusion + dark
  palette / standardPalette; saved_choice() reads QSettings ui/dark_theme
  else system luminance of the Window colour.
- Test lesson (intermittent 100% hang): a test that fires an action while
  a background worker is running can hit an UNMONKEYPATCHED modal
  (QMessageBox.information) — wait for `not window._extract_running` and
  make information() raise on unexpected use. Catch hangs with
  `kill -ABRT` + PYTHONFAULTHANDLER; the dump names the exact line.

## Phase 10 implementation notes

- `campaign.style` (migration 0008, default novel); CampaignService.create
  validates against STYLES; StoryPane shows a locked `style_label`
  (`set_style`), no combo. `NarrativeStyle.description` added for the wizard.
- Home screen: MainWindow central is a QStackedWidget (page 0 home with the
  five buttons, page 1 the play layout + Home button). `open_campaign(id)`
  selects, sets style+hook, and calls `story.maybe_open()`.
- Opening turn: `ConversationRepository.commit_opening` (assistant row,
  turn_id NULL so the idempotency index doesn't apply) +
  `StoryService.run_opening` (builds prompt via build_prompt with empty
  history; OPENING_INSTRUCTION + optional "Premise to honor: hook"; streams,
  commits nothing unless complete; refuses non-empty campaigns).
- Suggestions: `engines/narrative/suggest.py` (strict json_schema, 2 items,
  retry once, [] on failure — assist never breaks a turn). Pane chips are
  QPushButton flat; click = set input + send.
- Scenarios: `engines/scenario.py` — Scenario dataclass, three presets
  (Ashfall / Neon Drift / Harvest Hollow), BLANK, `generate_scenario`
  (strict schema: title/genre/tone/description/hook/entries 3-5/cast 1-3).
- `core/creator.py CampaignCreator.create(name, style, scenario, cast)`:
  campaign (description=hook) → world+entries → cast rows; on ANY failure
  the half-built campaign is deleted (no orphans).
- Wizard `interface/dialogs/new_campaign.py`: QStackedWidget pages; nav is
  plain QPushButtons (Qt6 removed Back/Next/Finish standard buttons);
  generation runs on the pool so the dialog never blocks; `collect()` only
  reads — MainWindow writes via the creator.
- Cast lock: `ConversationRepository.has_messages(campaign_id)`;
  refresh_cast disables New/Add/Remove once started ("Cast & journal").
- Auto memory: MainWindow.story.on_turn_committed → `_ExtractWorker`
  (try_acquire turn slot; skip if busy; MemoryExtractor.extract then
  resolve(accept=True) per row when auto_accept). `_extract_running` guard.
- CRITICAL Qt lessons (cost hours): (1) NEVER store `QThreadPool.
  globalInstance()` on an attribute — GC of the wrapper deletes the C++
  singleton (bus error). (2) Parentless dialogs dropped raw leave orphaned
  shiboken wrappers → crash at shutdown; ALWAYS `dialog.deleteLater()` in
  finally (production) and in test teardown. (3) Worker threads use the
  sqlite connection: test fixtures MUST `QThreadPool.globalInstance().
  waitForDone()` before the db_conn fixture closes it.
- Tests: +26 unit (`test_campaign_creator.py`: styles/migration/opening/
  suggestions/scenario-gen/creator incl. cleanup-on-failure/wizard/home/
  cast-lock/auto-memory) and +3 live (opening, generated scenario,
  suggestions) → 349 unit, 17 live.

## Phase 9 implementation notes

- Menu bar in `MainWindow._build_menus()`: File (New Ctrl+N, Export Ctrl+E,
  Import Ctrl+I, Quit Ctrl+Q), View (Memories Alt+M, World Alt+O, Rules
  Alt+R, Sim Alt+S, Re-check Strata F5), Help (About). Shortcuts set
  explicitly on the QAction (`\t`-in-label parsing does not apply here)
  with WindowShortcut context.
- About dialog: `QMessageBox.about` — GPL-3.0-or-later notice + the Strata
  repo link + the "AI only suggests, humans approve" contract in one line.
- Badges: `MainWindow.refresh_badges()` appends ` (n)` to Memories/Rules/Sim
  button text from each service's `pending(campaign_id)`; base label stored
  in the button's `baseText` property. Refreshed on selection change, after
  every review dialog closes, after auto-ticks, and after imports.
- Story pane: `_at_bottom()` (within 4px) — `_on_delta` and
  `reload_history` only follow the stream when the reader was already at
  the bottom; `reload_history(scroll_to_end=True)` forces it. Selecting a
  campaign now shows existing history immediately (ensure + reload).
  Dice row gained a "Log" button: `build_dice_history_menu()` (testable
  split) + `show_dice_history()` popup of the last 20 rolls
  (`expression → total (reason)`).
- Geometry persistence: `closeEvent` saves `saveGeometry()` to
  `QSettings("K-AI", "Kai-RPG")`; `_restore_geometry()` on startup.
  `main.py` sets organizationName.
- Test lessons: `QMenu.exec` CANNOT be monkeypatched in PySide6 (Shiboken
  C-level lookup wins; the modal loop hangs tests) — split menu construction
  from exec instead; `MemoryService.resolve(id, accept=True)`.
- Tests: +9 unit (`test_polish_ui.py`: menu titles/shortcut strings, About
  content, shortcut wiring through QAction.trigger, badge add/clear/
  empty-selection, dice menu content + empty state, history-on-select +
  at-bottom, geometry round-trip with tmp QSettings ini) → 321 unit total.

## Phase 8 implementation notes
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

## Future ideas (beyond the original plan)

The 0–9 plan is complete. Candidates for future work, in rough value order:

1. Multi-conversation support per campaign (alternate storylines) — the
   conversation table already allows several rows; UI + branch-from-turn.
2. Memory summary compaction: a human-gated job that folds old accepted
   memories into `summary`-kind entries when a campaign grows large.
3. Dice: advantage/disadvantage (`2d20kh1cs` style aliases), roll tables,
   and inline `[[2d6+3]]` parsing from player text into the log.
4. Game-rule packs: ship a small TOML-defined ruleset (stat names, skill
   list) that presets the stat keys and prompt wording per system.
5. Backup automation: nightly `conn.backup()` into data_dir/backups with
   rotation (the pre-migration backup already exists).
6. Accessibility/theme pass and README screenshots (manual step).

Core rule still governs everything: Python calculates and validates; the AI
only suggests; humans approve what becomes canon.

## How to resume work here

```bash
cd ~/Project/kai-rpg
cat RESUME.md ARCHITECTURE.md STRATA_AUDIT.md
.venv/bin/pytest                                   # 364 unit tests
KAI_LIVE=1 .venv/bin/pytest tests/integration      # 16 live tests; needs a configured AI endpoint
QT_QPA_PLATFORM=offscreen .venv/bin/python -m kairpg --offline   # headless smoke
kai-rpg                                            # the real thing (Wayland)
git status && git log --oneline                    # commits pushed to origin/main
```

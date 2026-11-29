# Changelog

All notable changes to Kai-RPG. Format follows Keep a Changelog; the project
adheres to semantic versioning once it ships.

## [Unreleased]

### Changed — no more pop-ups for World & Scenario work
- Scenario Generator, World Generator, World Editor and both Management
  screens are now drawn **inside the main window** as pages reached from
  the Extra page — full-screen friendly. Each has a ◀ Back button.

### Added — Race set presets
- The Races section leads with a preset dropdown (Classic Fantasy, High
  Fantasy, Dark Fantasy, Horror, Urban Fantasy, Science Fiction,
  Post-Apocalyptic, Mythic & Divine, Beast & Fae only, Humans only)
  like the other option fields; choosing **Custom…** opens the full
  tick-box roster and custom-race creator as before.

### Added — Settings, races, generation robustness (2026-11-28)
- **Settings page** (home: New Story / Load Story / Extra / **Settings**
  / Quit; also Ctrl+,): font family, size, colour, bold and italic for
  each text element (player lines, NPC dialogue, narration, system
  messages); background and accent colours; paragraph spacing and line
  height; message alignment; UI scaling; dialogue styling and
  dialogue/narration separation; auto-scroll toggle — all with a live
  preview, saved and applied instantly.
- **World Generator: one "Races & Creatures" section.** The "Non-human
  creatures" dropdown is gone; creatures and anthropomorphic races are
  merged into "Races" where everything is an individual checkbox —
  generic groups (Wild Animals, Domesticated Animals, Monsters, Mythical
  creatures) alongside every specific race, plus custom races. The
  Common/Uncommon/Rare/Mythical tiers are gone and the roster grew to
  ~70 peoples covering fantasy, fae folklore, beast tribes, aquatic,
  horror, divine/infernal, draconic and science-fiction worlds.
- Scenario and World generators can no longer contradict each other:
  picking a world locks the era and supernatural fields (the world owns
  them), and the prompt states the precedence.
- New `[generation]` config section: `scenario_max_tokens` (3000) and
  `world_max_tokens` (5000).

### Fixed — world generation died on long replies
- "model returned an empty completion" then "unbalanced JSON object in
  reply": the fallback answer was cut off mid-JSON by the token budget.
  Truncated replies are now repaired (open strings and brackets closed,
  dangling partial key dropped), the default world budget was raised,
  and half-written world entries survive parsing.

### Changed — Extra left the menu bar
- The menu bar is File / View / Help again; Extra is only the page.
  All Extra shortcuts (Ctrl+Shift+S, Ctrl+Shift+W, Ctrl+G, Ctrl+I,
  Ctrl+E) keep working as window shortcuts.

### Fixed — dark theme at startup (2026-11-28)
- The saved choice was read before the org/app names were set, so
  QSettings looked in the wrong file and the app always started light
  until you toggled twice. Names are set first now.

### Changed — Extra is a page, and it owns the tools
- Home is now New Story / Load Story / **Extra** / Quit; **Extra opens a
  page** (not a dropdown) with Scenario Management, World Management,
  Edit Story, Import Story, Export Story and Back.
- **Scenario Management**: create (generator), edit (generator opens the
  saved row and saves over it), delete — full life cycle.
- **World Management**: create, edit (entries + name/description),
  delete saved worlds.
- **Edit Story** from Extra edits *every* part of an ongoing story —
  nothing locked, including cast add/remove after the story began —
  behind a disclaimer that editing the past can have unexpected effects.
- Edit/Import/Export Story moved out of File into Extra (menu bar and
  page).

### Added — Extra generators, scenario library, generation fix (2026-11-28)
- **Fixed scenario generation**: local models often return an empty
  completion under a strict json_schema (their budget goes to reasoning),
  so every attempt failed and the wizard kept showing the same preset.
  Generation now allows a bigger output budget, retries WITHOUT the
  response format and extracts the JSON tolerantly (fences, chatter), and
  failures say what actually went wrong.
- New **Extra** menu: **World Generator** (Ctrl+Shift+W) and **Scenario
  Generator** (Ctrl+Shift+S).
- **Scenario Generator**: Basic (genre, world from your library, tone,
  premise AI/random/custom, starting situation, main conflict, time
  period, supernatural level, opening context) and Story & Gameplay
  (player role/origin, story scale, starting resources, knowledge level)
  as collapsible sections. Per-field dice + lock, global "Randomize
  Scenario" that respects locks, custom values, and a save/load library
  (migration 0010) so a dialled-in scenario seeds any future story.
- **World Generator**: twelve characteristics (technology, magic,
  civilization, society, density, geography, factions, threat, creatures,
  religion, anomalies, history), race tiers (Common/Uncommon/Rare/
  Mythical) with custom races and notes — same dice/lock/randomize rules.
  Saves straight into the world library with its lore entries; existing
  worlds get a full entry editor ("Edit saved world…").
- Edit Story's World section is now a simple **select an existing saved
  world**; all world creation and entry editing moved to Extra > World
  Generator. The New Story wizard dropped its AI generate button and
  gained **Load saved scenario…**.
- Every explicit choice is sent to the model as a hard requirement;
  unspecified fields stay the model's to invent.
- Tests: 382 unit (+13).

### Changed — it's a Story now, and playing is just playing (2026-11-28)
- Campaign → **Story** in everything the player sees (New Story, Load
  Story, Edit Story, the menus, the wizard).
- The play view lost the campaign panel and its ⋯ menu: now a slim top
  bar (◀ Home + story title), the story, and a Cast & Journal panel with
  a single **Open** button that reads a cast member's entry.
- All editing moved into the **Edit Story hub** (home screen button or
  File → Edit Story…, Ctrl+G): story details, cast (add/remove locked
  once the story begins), memories, world, rules, simulation, export and
  delete — with "(n waiting)" counts where reviews exist.
- **Fixed**: the background story-clock tick had a broken relative
  import and threw ImportError from its timer every check since Phase 7
  — auto-ticks work again (regression test added).

### Added — autonomous play, undo, edit, dark theme (2026-11-28)
- State changes are now automatic too: after each turn the AI's stat and
  inventory suggestions are applied by themselves ([mechanics] auto_apply,
  on by default) — every change still passes the same pure-Python
  validation, and the Rules dialog stays the audit trail.
- **Undo**: one-shot revert of your last action — the exchange, the stats,
  items, memories and dice rolls it produced. A snapshot is taken before
  every player turn and consumed by the revert, so you cannot chain undos;
  openings and plain browsing leave nothing to undo.
- **Edit campaign…** in the campaign menu: change name, premise and world
  while the story runs (style remains locked, the dialog says so).
- **Dark Theme** toggle in View: classic Fusion dark palette, persisted in
  QSettings; with no saved choice the app follows the system palette.
- Tests: +15 unit (undo semantics, auto-apply paths, edit dialog, theme)
  → 364 unit; fixed an intermittent suite hang (undo test raced the
  background maintenance worker into an un-patched modal dialog).

### Added — Phase 10 campaign creator & home screen (2026-11-28)
- Home screen on launch: New / Load / Import / Export Campaign and Quit;
  a Home button (Ctrl+H) returns from play.
- New Campaign wizard: name + narrative style (Novel, Roleplay, Cinematic,
  Minimal, RPG — each with a description) LOCKED to the campaign forever
  (migration 0008), a starting scenario (presets Ashfall / Neon Drift /
  Harvest Hollow, an AI-generated one from a one-line brief, or blank),
  and an optional cast page. Creating a campaign from a scenario builds
  the world, seed lore and cast in one step and cleans up on failure.
- The AI takes the first turn: fresh campaigns open with an assistant-only
  introduction to the world (streams like any turn; commit-on-success only).
- Suggested actions: two clickable chips after every turn; clicking sends
  that action. Pure assist — any failure just shows nothing ([story]
  suggestions = true).
- Cast becomes a journal: once a story has messages, adding/removing cast
  locks (editing stays) — new faces arrive through play.
- Autonomous memory: after each turn, extraction runs in the background and
  stores what it learns without a review click ([memory] auto_extract /
  auto_accept, both on by default; the Memories dialog remains for
  inspection and deletion). State changes stay human-gated.
- Also this round: campaign panel reduced to New + one ⋯ menu with
  selection-aware enablement (no more truncated button row); View →
  Campaign Panel toggle (Ctrl+B); Qt Wayland console spam silenced via
  QT_LOGGING_RULES; all dialogs now destroy via deleteLater (raw GC of
  parentless dialogs could crash the interpreter on this platform).
- Tests: +26 unit, +3 live → 349 unit, 17 live.

### Added — Phase 9 UI polish (2026-11-28) — final phase
- Menu bar: File (New Ctrl+N, Export Ctrl+E, Import Ctrl+I, Quit Ctrl+Q),
  View (Memories Alt+M, World Alt+O, Rules Alt+R, Sim Alt+S, Re-check
  Strata F5), Help (About Kai-RPG with the GPL notice, the Strata link and
  the "AI suggests, humans approve" contract).
- Pending-count badges: the Memories/Rules/Sim campaign-panel buttons show
  `(n)` while review queues hold items — refreshed on selection change,
  after dialogs close, after auto-ticks and after imports.
- Story pane: streaming follows the view only while you are at the bottom
  (scrolling up to re-read is never yanked back); selecting a campaign
  shows its existing history immediately; dice row gained a Log popup of
  the 20 most recent rolls (`expression → total (reason)`).
- Window geometry persists across launches via QSettings.
- Tests: +9 unit (menus/shortcuts/About, badge add+clear paths, dice menu,
  history-on-select, geometry round-trip) → 321. Note for future tests:
  `QMenu.exec` cannot be monkeypatched in PySide6 (C-level lookup wins and
  the modal loop hangs) — menu construction is now split from exec.

### Added — Phase 8 campaign management (2026-11-28)
- **Portable campaign documents** (`schema_version: 1`): one JSON file per
  campaign containing the campaign, its assigned world with lore entries,
  conversations and messages, cast characters with knowledge, memories,
  stats/inventory/dice log/state changes, and the sim clock with events.
  Cross-table links use character names and explicit `_ref`/`memory_ref` ids.
- **Transactional import**: the whole document is validated with Pydantic at
  the boundary, then written in a single transaction — any bad row rolls back
  everything (verified: no partial rows survive). FK insertion order is
  respected.
- Collision policy is never-overwrite: campaign-name and world-name
  collisions abort with a clear message; characters are the one merge —
  reused by name, existing persona untouched, knowledge facts deduped.
  Assistant `turn_id`s are re-prefixed (`impN-`) to honor the global
  idempotency index, with `memory.source_turn_id` remapped to match.
- Round-trip guarantee: export → import into a fresh database → export
  produces identical content (modulo timestamps and the turn-id prefix).
- UI: Export/Import buttons in the campaign panel; import shows a preview
  dialog listing exactly what the file contains, with an editable name to
  resolve collisions before anything is written; the new campaign is
  selected and its counts reported.
- Tests: +17 unit (document shape, round-trips through file and fresh DB,
  collision + partial-rollback checks, character reuse and knowledge dedupe,
  garbage rejection, mocked-dialog flows through the real window) → 312.

### Added — Phase 7 simulation (2026-11-28)
- Migration 0007: `sim_clock` (per campaign: story time, tick size in
  story-minutes, real-time interval, enabled, tick count) and `sim_event`
  (tick proposals → pending/applied/rejected, linked to the memory they
  become). `memory` rebuilt in-place to extend its source CHECK with
  `'simulation'` — rowids preserved so the FTS index stays valid, triggers
  recreated; verified by upgrading a populated v6 database.
- **Story clock ticks**: each tick advances in-world time and asks the model
  for 0–3 brief OFF-SCREEN events under a strict `json_schema` + Pydantic
  (fence-tolerant parsing, count/length caps, one retry). Clock advances
  only on a fully successful tick; a failed tick changes nothing.
- Approving an event creates an ordinary accepted memory
  (`kind=event, source=simulation`) — instantly recallable through the Phase
  4 FTS recall. Nothing becomes canon without a human click.
- **TurnSlot politeness for the single Strata slot**: background ticks may
  only start while the slot is free; story turns take it (blocking) around
  generation and release it in a finally. Interactive play never queues
  behind a tick started by us.
- UI: Sim dialog (clock display + due indicator, enable/step/interval, set
  story time, Tick now, approve/reject queue, tagged history) and a
  background timer (`[simulation] check_seconds`) that fires due clocks and
  reports to the status bar. Simulation is opt-in per campaign.
- Tests: +32 unit (year-crossing clock math, due-check edges, tick retry,
  pending-only storage, approve→memory provenance, TurnSlot exclusion with
  real threads, dialog offscreen) → 295; +1 live (real tick → valid pending
  events, clock advanced exactly one step) → 14.

### Added — Phase 6 RPG mechanics (2026-11-28)
- Migration 0006: `character_stat` (1–20 CHECK, key `[a-z0-9_]{1,24}`),
  `inventory_item` (quantity >0; owned items unique per owner+name NOCASE —
  shared items guarded in the service since UNIQUE never dedupes NULLs),
  `dice_log`, and `state_change` (pending/applied/rejected) for the
  human-gated suggestion flow.
- **Pure-Python dice, no eval**: regex parser for `d20`, `2d20+5`, `4d6kh3`,
  `4d6kl1` with hard bounds; seeded RNG for deterministic tests; every roll
  persisted to the dice log.
- `DiceService` / `MechanicsService`: stat set/adjust with bounds, per-owner
  item uniqueness, quantity changes (row deleted at zero), roll history.
- **AI suggests, Python validates, human decides**: `StateChangeSuggester`
  (strict `json_schema` + Pydantic + one retry) stores only `pending` rows;
  `StateChangeDialog` (Rules button) applies them exclusively through
  `MechanicsService`; a failed apply leaves the suggestion pending; double
  apply/reject is impossible (status-guarded update). Story turns never
  mutate state.
- UI: dice input + result label under the story input; manual change queue.
- Fix: story pane slots now update content before flipping the idle state,
  so observers of the idle buttons always see a consistent view (killed an
  intermittent test race).
- Tests: +76 unit (44 exhaustive dice, services, suggester, dialogs
  offscreen) → 263; +1 live (real model's suggestions validated, pending,
  applicable end-to-end) → 13.

### Added — Phase 5 worlds & lore (2026-11-28)
- Migration 0005: `world` (name unique NOCASE, genre, tone, description) +
  `world_entry` (kind location/item/faction/concept/lore; name unique per
  world; summary + details) with an external-content **FTS5** index over
  name+summary, plus `campaign.world_id` (FK, ON DELETE SET NULL).
- `WorldService`: validated world + entry CRUD, case-insensitive duplicate
  guards, and FTS entry search.
- Worlds are **authored static canon**, kept separate from Phase 4 memories
  (learned-in-play) in both schema and prompt sections.
- `campaigns.assign_world(id, world_id|None)`; deleting a world detaches it
  from campaigns (SET NULL) and cascades its entries — stories survive.
- `world_block` injected into the system prompt: header (genre/tone/
  description) + lore entries (FTS-matched first), budgeted. A campaign with
  no world is unchanged. System prompt now composes cast → world → memory.
- Config `[world] max_tokens`.
- UI: Worlds dialog (create/edit/delete worlds, assign/clear to the campaign,
  lore entry editor) and a World button in the campaign panel.
- Tests: +31 unit (world/entry CRUD, validation, per-world uniqueness, FTS,
  assign/SET-NULL cascade, world_block + three-block ordering + isolation,
  dialog offscreen, config) and 1 live test (real turn honors world lore).

### Added — Phase 4 memory (2026-11-28)
- Migration 0004: `memory` (campaign-wide or per-character; kind
  fact/event/summary; importance 1–5; status pending/accepted/rejected;
  pinned) + an external-content **FTS5** index (porter+unicode61) kept in sync
  by insert/update/delete triggers.
- `MemoryService`: add (validated), pending queue with human accept/reject,
  pin, remove, and FTS5 search. Free text is turned into a safe OR-of-quoted-
  terms MATCH so user input can never break query syntax.
- **AI suggests, Python validates, human decides**: `MemoryExtractor` asks the
  model for candidates under a strict `json_schema`, validates with Pydantic,
  retries once on malformed output, then stores ONLY `pending` rows — never
  auto-accepts. Unknown character names fall back to campaign scope.
- Recall: `build_recall_block` injects accepted memories into the system prompt
  — a campaign "canon" section plus per-character private sections; pinned
  first, then FTS-ranked, budgeted. Personal memories appear only under their
  own character and only when that character is in the cast.
- Story turns accept an injected `recall_provider`; the recall block joins the
  budgeted system prompt alongside the cast block.
- Config `[memory]`: `recall_max_tokens`, `extract_turns`, `extract_max_memories`.
- UI: Memories dialog — AI suggestion queue (Accept/Reject), extraction on a
  worker, canon list with pin/delete, and manual add with scope (campaign or a
  cast member) + importance.
- Tests: +43 unit (service/FTS/cascades/persistence, extraction incl. retry +
  validation + dedupe + cap + strict-schema request, recall isolation + budget +
  prompt capture, dialog offscreen) and 2 live tests (real extraction, real
  recall). Suite: 156 unit + 11 live.

### Added — Phase 3 characters (2026-11-28)
- Migration 0003: `character` (persona fields; name unique case-insensitively;
  role player/npc/companion), `character_knowledge` (unique per
  character+fact, cascades), `campaign_character` cast links.
- `CharacterService`: validated CRUD, per-character knowledge (idempotent add),
  campaign cast add/list/remove — removing from cast never deletes the
  character.
- **Knowledge isolation by construction**: each character's prompt persona
  embeds only its own facts; the story system prompt is asserted leak-free in
  tests (sections split per character).
- Story turns embed the campaign cast (persona + speech + knowledge) via an
  injected `cast_provider`, keeping `core` decoupled from the character engine.
- UI: character sheet editor dialog (all persona fields + knowledge list with
  add/remove sync) and a Cast roster panel (New / Add existing / Edit /
  Remove; double-click to edit).
- Tests: +34 (service, isolation, prompt embedding, dialog + roster offscreen)
  and 1 live test where the real model introduces a cast character by name.

### Added — Phase 2 storytelling (2026-11-27)
- Migration 0002: `conversation` + `message` tables with per-turn `turn_id`
  and a unique index making the assistant commit idempotent (retries never
  duplicate).
- Narrative engine: 5-style registry (novel, roleplay, cinematic, minimal,
  rpg) + token-budgeted context builder (keeps newest turns; never drops the
  system prompt or current input).
- `StoryService.run_turn`: framework-agnostic turn generator — streams deltas,
  honours a cancel event, commits exactly once, leaves **no partial message**
  on cancel/error. `EmptyGenerationError` explains reasoning-ate-the-budget.
- Story pane UI: message view, streaming output, style picker, Send/Stop,
  error banner with input restore; runs on a worker pool, UI never blocks.
- Config `[story] style` and `[budgets] max_prompt_tokens/max_output_tokens`.
- Provider is re-resolved every turn → a model switch in Strata is a no-op.
- Tests: +29 (styles, context, story service incl. cancel/idempotency/
  persistence, story pane offscreen) and 2 live end-to-end turn tests.

### Added — Phase 1 foundation (2026-11-27)
- `kairpg` package: TOML config (XDG paths, Strata overrides), rotating-file
  logging, SQLite foundation (WAL, FK, atomic numbered migrations, online
  backups), campaign repository + validated service.
- Model-agnostic Strata layer: discovery (ready-file → key probe → `/v1/models`),
  `Provider` protocol, `StrataProvider` (SSE streaming, reasoning separation,
  cancellation), `MockProvider`.
- Qt main window: campaign create/open/rename/delete, details pane, live Strata
  status on a background worker. Entry points `kai-rpg` / `python -m kairpg`.
- 50 unit tests; offscreen GUI verified; live Strata suite still green.

### Added
- Project licensed under GPL-3.0-or-later (`LICENSE`, verbatim FSF text);
  documentation links the upstream Strata project
  ([Niko1221/Strata](https://github.com/Niko1221/Strata)).
- GitHub remote `K-code-AI/kai-rpg`; branch `main` pushed.

### Added — Phase 0 (2026-11-27)
- Project repository initialized (`master`, nothing committed by design).
- `STRATA_AUDIT.md`: full audit of the local Strata 0.2.13 installation — verified
  API surface (OpenAI Chat Completions / Responses, Anthropic Messages), streaming,
  structured output, cancellation, concurrency, discovery, and limitations.
- `ARCHITECTURE.md`: component boundaries, turn pipeline, state-vs-words rule.
- `DEPENDENCIES.md`: verified stack (Python 3.14.10, PySide6 6.12, pydantic 2.14,
  pytest 9.2, httpx 0.29, SQLite 3.53.4 + FTS5) and deliberate exclusions.
- `RESUME.md`: living status document.
- `tests/integration/test_strata_live.py`: live Strata smoke tests
  (6 passed on 2026-11-27; skipped unless `KAI_LIVE=1`).
- `pyproject.toml`, `README.md`, `.gitignore`, venv with verified dependencies.

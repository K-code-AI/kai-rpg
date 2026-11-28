# RESUME.md — Kai-RPG working state

_Last updated: 2026-11-27 — **Phase 2 complete**._

## Current status

**Phase 0 (Research & Preparation): DONE** — see STRATA_AUDIT.md.
**Phase 1 (Application Foundation): DONE.** Qt app boots with campaign
management on migrated SQLite and a model-agnostic Strata layer.
**Phase 2 (AI integration & storytelling): DONE.** Interactive streamed story
turns work end-to-end: 5 narrative styles, token-budgeted context, cancel-safe
turns that never commit partial state, idempotent per-turn persistence, and a
story pane that streams without blocking the UI. 79 unit tests pass; 8 live
tests (incl. 2 real streamed turns with context recall) pass against Strata.
Repo: <https://github.com/K-code-AI/kai-rpg> (`main`), **GPL-3.0-or-later**.

## Phase 2 implementation notes

- Migration `0002_conversations.sql`: `conversation` (1 per campaign) +
  `message` (role/content/style/turn_id). Partial unique index on
  `(turn_id) WHERE role='assistant'` makes the commit idempotent.
- `kairpg/engines/narrative/styles.py`: `NarrativeStyle` registry, ids
  novel/roleplay/cinematic/minimal/rpg; all share the "never narrate the
  player" guardrail. `context.py`: `build_prompt(style, history, text,
  max_prompt_tokens)` keeps newest turns, always keeps system + current;
  char/4 token heuristic (tokenizer is a later upgrade).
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

## Next tasks (Phase 3 — Character system)

1. Migration 0003: `character` (name, role, appearance, personality, background,
   motivations, fears, goals, speech, emotional state) + `character_knowledge`
   (fact, source, learned_at) + `campaign_character` link (party/NPC, present).
2. `engines/character/`: character model + service (create/update/list), with
   validation; keep persona fields as structured text for prompt injection.
3. Character sheet editor dialog; roster panel in the main window.
4. Knowledge separation: characters only see their own knowledge rows; provide
   `knowledge_for(character)` for prompt assembly (Phase 4 will fill it via
   memory extraction). Do NOT let one character's facts leak to another.
5. Distinct-voice wiring: the character service renders each NPC's persona +
   speech into the narrative system prompt so voices differ.
6. Tests (mock provider): identity persists across restart; two characters keep
   distinct personalities; a fact learned by A is not visible to B.

Note: Phase 3 is character *identity and knowledge structure*. Memory
extraction/retrieval is Phase 4; worlds are Phase 5. Build in order.

## How to resume work here

```bash
cd ~/Project/kai-rpg
cat RESUME.md ARCHITECTURE.md STRATA_AUDIT.md
.venv/bin/pytest                                   # 79 unit tests
KAI_LIVE=1 .venv/bin/pytest tests/integration      # 8 live tests; needs Strata
QT_QPA_PLATFORM=offscreen .venv/bin/python -m kairpg --offline   # headless smoke
kai-rpg                                            # the real thing (Wayland)
git status && git log --oneline                    # commits pushed to origin/main
```

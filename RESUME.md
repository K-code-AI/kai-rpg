# RESUME.md — Kai-RPG working state

_Last updated: 2026-11-27 — **Phase 0 complete**._

## Current status

**Phase 0 (Research & Preparation): DONE.** The environment was audited, live
communication with the Strata server was demonstrated and automated as a test, the
project repository and initial documentation exist. No application code beyond the
live smoke test was written (per plan). Nothing in the Strata installation was
modified.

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
- **Strata 0.2.13** (AppImage) running; engine component 0.1.69-cuda13; model
  `qwen3.8-flash-next-unsloth-ud-q4_k_xl` (reasoning + vision), 262,144-token
  context, single slot. HTTP API on `http://127.0.0.1:18500` (port not fixed —
  discover at runtime).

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

- Live suite `tests/integration/test_strata_live.py`: **6 passed** (health, models,
  completion, stream, structured, cancel-safe) against the real server, 2026-11-27.
- Ad-hoc curl verifications during the audit (auth 401 behaviour, unknown routes
  404, `/status`/`/slots`/`/props`, Anthropic + Responses endpoints, disconnect
  recovery, concurrent requests) — all recorded in STRATA_AUDIT.md.
- PySide6 import + offscreen Qt instantiation under Python 3.14: OK.

## Important architectural decisions (so far)

1. **Provider**: httpx + OpenAI Chat Completions over loopback with bearer auth;
   discovery via ready-file → instance configs → health/model probe; config override
   for base_url/key/model. Read-only on Strata state files.
2. **State ownership**: Python owns all game state and dice; AI output is data that
   must pass Pydantic validation before a single-row commit (one transaction per
   turn, idempotent retries via turn id).
3. **Storage**: SQLite (WAL) as sole source of truth; FTS5 for retrieval; numbered
   SQL migrations + `PRAGMA user_version`; no vector DB.
4. **Stack**: Python 3.14 + PySide6 in a uv-managed venv; deps kept to
   PySide6/pydantic/httpx/jsonschema (+pytest). No requests, no alembic, no
   tomli-w (config TOML is read-only for the app).
5. **Concurrency**: UI thread never blocks on AI; one narrative generation in
   flight; background AI jobs deferred while `/status` shows busy.
6. Import direction and component boundaries fixed in ARCHITECTURE.md.
7. **The model is swappable — build against the Strata API only.** The machine
   hosts one model at a time (the build model also drives the dev session), so no
   live A/B of alternative models is possible during development; the user changes
   models in Strata at will. Consequences: model id never hardcoded (always from
   discovery); per-purpose token budgets in config, not code; the app re-discovers
   (ready-file → key probe → `/v1/models`) on demand, so a model switch mid-project
   is just a reconnect; any model-specific tuning ships later as config + a
   user-runnable A/B harness. Candidates noted: Qwen3.6-35B-A3B (fit rules cite a
   5070 calibration; ~3B active), Inkling-2-Mini SQ-15; Hy4-Flash parked.

## Known problems / watch-outs

- The shared model is the same server driving the user's interactive Strata chat →
  kai-rpg queues behind it; background jobs must be polite (`/status` checks).
- Reasoning model: with small `max_tokens` you get empty `content`
  (`finish_reason: length`). Every prompt needs a reasoning-aware output budget.
- Port/key rotate across Strata launches; anything hardcoded will break.
- Live tests take ~1–2 min wall-clock when the engine is cold (prefill ~50 tok/s).
- No system pip on Gentoo: document `uv` workflow for any future setup steps.

## Next tasks (Phase 1 — Application Foundation)

1. Package skeleton (`app/`, `core/`, `storage/`) — created only when implemented.
2. Port the audit's discovery code into `ai/discovery.py` (proper module + unit
   tests with fake filesystem fixtures).
3. Config management: TOML at `~/.config/kai-rpg/config.toml` (read via `tomllib`),
   app data dir decision (XDG `~/.local/share/kai-rpg/`).
4. SQLite foundation: WAL, foreign keys, `PRAGMA user_version` migration runner,
   first migration (campaigns table + minimal save metadata), backup-before-migrate.
5. Logging setup (rotating file under app log dir).
6. Qt main window shell: campaign list / create / open / rename / delete, story
   pane placeholder; verify it shows on this Wayland session.
7. Save/load = the DB itself (open campaign → state present); restart-persistence
   acceptance test with a mock provider.
8. Decide asyncio↔Qt bridge (small spike: QtAsyncio vs QThread+loop) before
   Phase 2 streaming work.

## How to resume work here

```bash
cd ~/Project/kai-rpg
cat RESUME.md STRATA_AUDIT.md ARCHITECTURE.md DEPENDENCIES.md
.venv/bin/pytest                      # unit suite (empty until Phase 1)
KAI_LIVE=1 .venv/bin/pytest tests/integration/test_strata_live.py   # needs Strata running
git status                            # nothing committed yet by design; commit is the user's call
```

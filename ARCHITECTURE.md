# ARCHITECTURE.md — Kai-RPG (Phase 0 baseline)

Status: Phase 0. This document records the agreed architectural boundaries. Modules
listed here are *planned*, not yet created — per the plan, we do not create empty
modules; each appears when Phase 1+ implements it.

## 1. Shape

A single-process desktop app: **PySide6 GUI + asyncio core + SQLite**, talking to
the configured AI endpoint — any OpenAI- or Anthropic-compatible server — over
HTTP. No web server, no daemons, no network requirement beyond that endpoint.

```
┌──────────────────────────── PySide6 UI (QThreads/async bridge) ───────────────────────────┐
│  story view · character/world/inventory panels · editors · inspectors · timeline          │
└──────────────────────────────────────┬─────────────────────────────────────────────────────┘
                                       │ signals / events (UI never blocks on AI)
┌──────────────────────────────────────▼─────────────────────────────────────────────────────┐
│                                     Application Core                                       │
│   turn coordinator · event bus · save/load · background task scheduler                     │
├──────────────┬──────────────┬──────────────┬──────────────┬──────────────┬─────────────────┤
│ Narrative    │ Character    │ Memory       │ World        │ Light RPG    │ Simulation      │
│ engine       │ engine       │ engine       │ engine       │ engine       │ engine (Ph.7)   │
├──────────────┴──────────────┴──────────────┴──────────────┴──────────────┴─────────────────┤
│                    AI integration layer (provider protocol + OpenAI/Anthropic providers)   │
│     connection resolution · prompt construction · context budgeting · SSE · cancel        │
│        structured-output validation · mock provider (tests)                                │
├─────────────────────────────────────────────────────────────────────────────────────────────┤
│                     Storage: SQLite (authoritative) · FTS5 · migrations · repos            │
│                     + JSON import/export · backups                                         │
└─────────────────────────────────────────────────────────────────────────────────────────────┘
```

## 2. The one rule that shapes everything

**Python owns state; the AI owns words.** Every AI output is *input data*: parsed,
validated (Pydantic), and only then committed inside a DB transaction. Dice,
attributes, inventory, quest state, relationship numbers are computed only in
Python. The AI endpoint can fail, stream garbage, or be cancelled mid-token
without corrupting a campaign.

Consequences:

- Turn pipeline is transactional with a unique `turn_id`; a turn's DB writes happen
  in one commit after validation. Retry with the same `turn_id` is idempotent
  (planned: `turn_id` unique key on the event log + staged changes).
- AI calls are declared by *purpose* (narrate / interpret-action / extract-memories
  / npc-decide) with per-purpose token budgets, sampling profiles, and output
  schemas — all in one module so prompt changes don't scatter.
- A mock `Provider` (same protocol) backs all tests except opt-in live tests.

## 3. Component boundaries (import direction: top → bottom only)

| Layer | Module (planned) | Owns | Never does |
| --- | --- | --- | --- |
| UI | `interface/` | widgets, view-models | direct DB writes, raw HTTP |
| Core | `core/` | turn coordination, event bus, campaigns, save/load | prompt text, SQL |
| Engines | `engines/{narrative,character,memory,world,rpg,simulation}/` | domain logic, state transitions | HTTP, Qt |
| AI | `ai/` | provider protocol, OpenAI/Anthropic providers, connection resolution | knowing about campaigns' internals |
| Storage | `storage/` | schema, migrations, repositories, FTS5, backups | business rules |

Engines communicate through the core event bus and repositories, never by importing
each other's internals. This keeps Phase 4 (memory) and Phase 7 (simulation) — the
two most cross-cutting systems — pluggable.

## 4. Story turn pipeline (target of Phases 1–2; fixed contract later)

1. input → 2. resolve campaign/scene → 3. fetch characters/world → 4. retrieve
memories → 5. AI interprets action (structured) → 6. mechanics decision (Python) →
7. deterministic resolution (Python RNG, seeded per turn) → 8. AI narrates (streamed)
→ 9. validate proposed changes → 10. commit (one transaction) → 11. record event →
12. enqueue memory extraction (background, deferred while the AI slot is busy) → 13. UI
update. Steps 1–4 and 11–13 run even if 5–10 fail; failure leaves the turn marked
`failed` and recoverable.

## 5. Concurrency model

- asyncio for AI I/O and background jobs; SQLite accessed from a single writer
  thread (WAL mode) behind repository interfaces; Qt main thread never awaits HTTP.
- One in-flight *narrative* generation per campaign at a time; background jobs
  (extraction, simulation ticks) are low priority and yield to interactive use —
  many endpoints are single-slot shared servers (the TurnSlot keeps that case
  polite).

## 6. Data & persistence

- SQLite = the single source of truth. FTS5 for text search/retrieval (no vector DB
  unless proven insufficient). Migrations: numbered SQL scripts + `schema_version`,
  applied in transactions; DB lives under app data dir per-campaign or one shared DB
  with campaign scoping (decision at Phase 1 start; lean: one shared DB + FKs,
  export composes per-campaign JSON).
- Universes → worlds → campaigns; campaign-specific changes are overlays, never
  silent edits to shared universe rows (Phase 5).
- Backups: pre-migration and pre-checkpoint copies; JSON export must be sufficient
  to rebuild a campaign (Phase 8).

## 7. AI integration (endpoint-generic)

- `ai/connection.py` resolves the connection: `[ai]` config → `KAI_AI_*` /
  `OPENAI_API_KEY` / `ANTHROPIC_API_KEY` env vars → defaults. A legacy
  `[strata]` table is still honoured as OpenAI overrides.
- `ai/provider.py` implements the `Provider` protocol twice:
  - `OpenAIProvider` — OpenAI Chat Completions (`/chat/completions`, SSE);
    works with OpenAI, Ollama, vLLM, llama.cpp, LM Studio, Strata, …
  - `AnthropicProvider` — Messages API (`/v1/messages`, SSE); system messages
    split out; structured output delivered as a forced tool call whose JSON
    input surfaces as the reply text; `thinking_delta` maps to reasoning.
- Streaming SSE; reasoning separated from content; cancellation = client
  disconnect.
- Structured output is *validate-after-generation* on both families →
  retry-then-fail policy is ours (engines parse leniently and retry once).
- Reasoning tokens come out of `max_tokens` → per-purpose output budgets.
- The endpoint is user-owned: kai-rpg never mutates it, only talks to it.

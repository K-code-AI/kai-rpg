# Kai-RPG — Local Story Engine

Local-first desktop application for AI-powered interactive storytelling, character
roleplay, persistent worlds, and light RPG gameplay. The AI backend is **any
OpenAI- or Anthropic-compatible endpoint** — OpenAI, Anthropic, Ollama, vLLM,
llama.cpp, LM Studio, or your own server; kai-rpg manages all story, character,
memory, world, and game state itself in SQLite, fully offline.

**Current status: all phases complete (0–10) + endpoint-generic AI layer.**
The app opens on a home
screen; **New Campaign** walks you through style (locked per campaign),
a starting world (presets, AI-generated from a one-line brief, or blank)
and an opening cast — then the AI introduces you to the world itself.
After each turn you get two suggested actions or type your own. The cast
becomes a journal once play begins; memories and state changes maintain themselves behind a one-shot **Undo**;
dice,
stats and inventory stay pure-Python; state changes and world events wait
for your approval. Whole campaigns export/import as one JSON file.
A **Settings** page restyles the read: per-element fonts and colours
(player, dialogue, narration, system), background and accent, spacing,
line height, alignment, UI scaling, dialogue formatting and separation,
auto-scroll — with a live preview. The **Extra** page manages saved
scenarios and worlds — generators, editors and managers all drawn
inside the window, never as pop-ups — with ready-made race presets per
genre (Custom opens the full tick-box roster) — and every part of an
ongoing story. Fully
local; the model and endpoint are yours to swap at any time.

## Choosing your AI

Create `~/.config/kai-rpg/config.toml` (or set the env vars):

```toml
[ai]
provider = "openai"                      # "openai" | "anthropic"
base_url = "https://api.openai.com/v1"   # any compatible endpoint
api_key  = ""                            # or OPENAI_API_KEY / ANTHROPIC_API_KEY
model    = ""                            # "" = auto (first served, or a default)
```

Examples: Ollama → `base_url = "http://localhost:11434/v1"`, `model = "llama3.1"`;
Anthropic → `provider = "anthropic"` with `ANTHROPIC_API_KEY`; a Strata install
still works as-is (it speaks OpenAI Chat Completions — a legacy `[strata]`
table is also still honoured).

## Quick start (development)

```bash
cd ~/Project/kai-rpg
uv pip install --python .venv/bin/python -e ".[dev]"   # deps + editable install
kai-rpg                                                # run the app
.venv/bin/pytest                                       # unit suite

# Live smoke test against your configured endpoint (skipped unless KAI_LIVE=1)
KAI_LIVE=1 .venv/bin/pytest tests/integration/test_ai_live.py -v
```

## Documentation map

| File | Contents |
| --- | --- |
| `RESUME.md` | **Start here.** Current status, decisions, next tasks. |
| `STRATA_AUDIT.md` | Historical: the original Phase 0 Strata audit (pre end-point-generic layer). |
| `ARCHITECTURE.md` | Component boundaries, turn pipeline, the state/words rule. |
| `DEPENDENCIES.md` | Verified dependency set and deliberate exclusions. |
| `documentation/` | Will hold DATABASE.md, AI_INTEGRATION.md, GAME_RULES.md as their phases begin. |

## Ground rules (abridged from the development plan)

- Python owns game state and mechanics; the AI produces text and *proposals* only.
- SQLite is the authoritative store; every AI-driven change is validated first.
- The AI endpoint is user-owned: never mutate it, only talk to it.
- Work phase by phase; no empty scaffolding; tests alongside functionality.

## License

Copyright (C) 2026 K-AI

This program is free software: you can redistribute it and/or modify it under the
terms of the GNU General Public License as published by the Free Software
Foundation, either version 3 of the License, or (at your option) any later version
(SPDX: `GPL-3.0-or-later`). See [LICENSE](LICENSE) for the full text.

kai-rpg bundles no AI code or models; it talks to whichever OpenAI- or
Anthropic-compatible endpoint you configure.
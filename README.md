# Kai-RPG — Local Story Engine

Local-first desktop application for AI-powered interactive storytelling, character
roleplay, persistent worlds, and light RPG gameplay. Uses the existing local
**[Strata](https://github.com/Niko1221/Strata)** installation as its AI backend;
kai-rpg manages all story, character, memory, world, and game state itself in
SQLite, fully offline.

**Current status: all phases complete (0–10).** The app opens on a home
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
local; the model behind Strata is yours to swap at any time.

## Quick start (development)

```bash
cd ~/Project/kai-rpg
uv pip install --python .venv/bin/python -e ".[dev]"   # deps + editable install
kai-rpg                                                # run the app
.venv/bin/pytest                                       # unit suite

# Live smoke test against the running Strata server (skipped unless KAI_LIVE=1)
KAI_LIVE=1 .venv/bin/pytest tests/integration/test_strata_live.py -v
```

## Documentation map

| File | Contents |
| --- | --- |
| `RESUME.md` | **Start here.** Current status, decisions, next tasks. |
| `STRATA_AUDIT.md` | Phase 0 audit: verified Strata API, quirks, integration approach. |
| `ARCHITECTURE.md` | Component boundaries, turn pipeline, the state/words rule. |
| `DEPENDENCIES.md` | Verified dependency set and deliberate exclusions. |
| `documentation/` | Will hold DATABASE.md, AI_INTEGRATION.md, GAME_RULES.md as their phases begin. |

## Ground rules (abridged from the development plan)

- Python owns game state and mechanics; the AI produces text and *proposals* only.
- SQLite is the authoritative store; every AI-driven change is validated first.
- Never modify the Strata installation; treat it as a shared, user-owned server.
- Work phase by phase; no empty scaffolding; tests alongside functionality.

## License

Copyright (C) 2026 K-AI

This program is free software: you can redistribute it and/or modify it under the
terms of the GNU General Public License as published by the Free Software
Foundation, either version 3 of the License, or (at your option) any later version
(SPDX: `GPL-3.0-or-later`). See [LICENSE](LICENSE) for the full text.

kai-rpg is an independent application that talks to a locally running
[Strata](https://github.com/Niko1221/Strata) server over loopback HTTP; it bundles
no Strata code or models.

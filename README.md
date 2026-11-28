# Kai-RPG — Local Story Engine

Local-first desktop application for AI-powered interactive storytelling, character
roleplay, persistent worlds, and light RPG gameplay. Uses the existing local
**Strata** installation as its AI backend; kai-rpg manages all story, character,
memory, world, and game state itself in SQLite, fully offline.

**Current status: Phase 0 complete** (environment audit). No application code yet.

## Quick start (development)

```bash
cd ~/Project/kai-rpg
uv venv --python 3.14 .venv          # already created
uv pip install --python .venv/bin/python -e ".[dev]"   # once Phase 1 adds the package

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

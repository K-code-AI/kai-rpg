# Changelog

All notable changes to Kai-RPG. Format follows Keep a Changelog; the project
adheres to semantic versioning once it ships.

## [Unreleased]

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

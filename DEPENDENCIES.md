# DEPENDENCIES.md — Phase 0 evaluation

Host: Gentoo (`k-gentoo`), Python **3.14.10** (system, GCC-built), no system pip —
package management via **uv** (`~/.local/bin/uv`). Project venv: `kai-rpg/.venv`
(Python 3.14).

## Verified installed in `.venv` (2026-11-27)

| Package | Version | Purpose | Verified |
| --- | --- | --- | --- |
| PySide6 | 6.12.0 | GUI (Qt 6.12.0) | imports OK; offscreen `QApplication` runs; **all `.so` deps resolve**, `libqwayland.so` plugin deps fully resolved (host session is Wayland) |
| pydantic | 2.14.4 | models + AI-output validation | import OK |
| pytest | 9.2.0 | tests | import OK |
| httpx | 0.29.0 | Strata HTTP/SSE client | import OK (used for live probes via curl equivalent) |
| jsonschema | latest | validate `json_schema` structured output client-side too | import OK |

## From the standard library (no dependency)

- `sqlite3` — SQLite **3.53.4**, **FTS5 compiled in** (verified via
  `pragma_compile_options`). Note: `enable_load_extension` unavailable — extension
  loading is off, which rules out sqlite-vec-style extensions. Consistent with the
  "no vector DB" decision.
- `tomllib` — TOML configuration reading.
- `json`, `random`, `secrets`, `hashlib`, `logging`, `asyncio`, `dataclasses`,
  `typing` — everything else the plan needs.
- TOML *writing*: stdlib only reads TOML. Decision: config is user-edited (TOML,
  read-only for the app); app-owned state goes to SQLite/JSON. No `tomli-w`.

## Intentionally NOT used

- **requests/urllib3** — httpx covers sync+async+SSE cleanly.
- **sqlite-vec / FAISS / sentence-transformers** — plan forbids a vector DB until
  FTS5 + conventional retrieval are proven insufficient; that decision stands on
  its own merit (and survives a model swap). Revisit only with measured retrieval
  failures, not by default.
- **tomli-w** — see above.
- **QtAsyncio / qasync** — evaluate at Phase 1; PySide6 6.12 ships QtAsyncio, but a
  plain QThread + asyncio loop bridge is often simpler. Decide with a spike, keep it
  behind one small module.
- **alembic** — overkill; numbered SQL migrations + `PRAGMA user_version` instead.
- **pyqt/GTK anything** — Qt/PySide6 chosen.

## Optional later (only when their phase arrives)

- `pytest-asyncio` (if the async test story needs it — pytest 9 + anyio/QtAsyncio
  alternatives evaluated then), `qtawesome`/icons (Phase 9), `Pillow` only if Phase 9
  image support lands.

## Constraints recorded for later phases

- Gentoo + no system pip ⇒ everything installs through `uv` into the project venv;
  keep `pyproject.toml` as the single dependency source (`uv sync`-able, offline
  installable from a wheel cache — supports the offline requirement).
- PySide6 wheels bundle Qt 6.12; on Wayland no extra system packages were needed
  beyond what's already present (libGL, libxkbcommon present).
- Memory budget: the ~109 GB resident model is the **build-phase model** (the same
  Strata instance also serves development/agent sessions). After the build, a
  smaller model is planned for everyday play, restoring RAM headroom. So
  memory-light kai-rpg design (no local embeddings model, no giant in-RAM caches)
  stays as good practice, but it is **not** a hard constraint imposed by the
  current model.

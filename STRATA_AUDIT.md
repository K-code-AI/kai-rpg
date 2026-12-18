# STRATA_AUDIT.md — Phase 0 Audit of the Local Strata Installation

> **Historical.** The AI layer no longer depends on Strata: kai-rpg now talks to
> any OpenAI- or Anthropic-compatible endpoint (`ai/connection.py` +
> `ai/provider.py`). This audit remains useful as the record of the OpenAI-
> compatible wire behaviour the generic provider still relies on.

Audit date: 2026-11-27. Audited host: `k-gentoo` (Gentoo, kernel 6.18.60-dist-bin, x86_64).
Strata is developed at <https://github.com/Niko1221/Strata>.
**Strata was not modified in any way.** All findings come from reading its files,
reading its bundled source (AppImage mount, read-only), and issuing normal HTTP requests.

---

## 1. What is installed

| Item | Value |
| --- | --- |
| Product | Strata Desktop (AppImage) |
| Version | 0.2.13 (`/Data/LocalAI/Strata-0.2.13-linux-x86_64.AppImage`) |
| Inference component | engine `0.1.69-linux-x86_64-cuda-cuda13` |
| Bundled control Python | CPython 3.12 (private, inside the AppImage; not ours to use) |
| Model dir | `/Data/LocalAI/Strata-data/models` |
| User state | `~/.strata/`, `~/.config/strata/`, `~/.local/share/strata/`, `~/.local/state/strata/` |
| Hardware | RTX 5070 12 GB (driver 615.78.08), i5-12600KF, 126 GB RAM |

Live processes at audit time (Nov 26 launch, still running):
`strata-desktop` (window), a Node host (`host/server/index.mjs`), a control-runtime,
the `serve.server` HTTP frontend on **127.0.0.1:18500**, the `strata` engine
(GGUF MoE model, CPU+GPU hybrid with `--kv int8`, speculative decoding via `dflash2`
draft), and a separate `strata-vision` helper process.

Loaded model: **`qwen3.8-flash-next-unsloth-ud-q4_k_xl`** (Qwen3.8 Flash Next, UD
Q4_K_XL, sharded GGUF). This is a **reasoning model with vision input**. It is the
model currently serving *this very agent session*, so kai-rpg requests will queue
behind interactive use (single slot, serialized).

## 2. How to discover and connect (verified working)

Connection discovery, in the order the audit verified each piece:

1. **Ready file** (authoritative, per launch):
   `~/.local/state/strata/runtime/app-<n>-<hash>.ready.json`
   ```json
   {"api_state":"ready","api_url":"http://127.0.0.1:18500","bound_port":18500,
    "model_id":"qwen3.8-flash-next-unsloth-ud-q4_k_xl","model_state":"ready",
    "pid":851518,"instance_id":"...","schema_version":1}
   ```
   The file name hash changes per launch; glob `app-*.ready.json` and pick the newest
   whose `api_state`/`model_state` are `ready` and whose `pid` is alive.
2. **API key**: each native-instance config
   `~/.strata/data/native-instances/<uuid>.json` contains `"api_key": "<64-hex>"`,
   `"port"`, `"model_name"`. Used as `Authorization: Bearer <key>`.
   **Gotcha (found by the smoke test):** four instance configs exist and *all four
   share port 18500 with different keys*; the ready-file's `instance_id` does not
   match any config filename. Matching by port alone picks the wrong key (401).
   Correct discovery: collect all configs whose `port` matches, sort by mtime, and
   probe each key against `GET /v1/models` until one returns 200.
   (Implemented and verified in `tests/integration/test_strata_live.py`.)
3. **Health probe** (no auth): `GET /health` → 200 with
   `{"status":"ok","max_context":262144,"model":"...","images":true,"api_key":true,
   "image_generation":false,"loaded":true,"service":"strata"}`.
   Wrong/missing key on other routes → 401 `authentication_error` (verified).

**Port 18500 is the current value, not a guarantee** — it comes from the instance
config; always read the ready file / instance config at startup.

## 3. API surface (extracted from `serve/server.py` routes + live probes)

### Inference endpoints (all verified live ✅)

| Endpoint | Family | Status |
| --- | --- | --- |
| `POST /v1/chat/completions` | OpenAI Chat Completions | ✅ verified (non-stream, stream, structured, stop, cancel) |
| `POST /v1/responses` | OpenAI Responses | ✅ verified (reasoning items in `output`) |
| `POST /v1/messages` (+ `/count_tokens`) | Anthropic Messages | ✅ verified (`thinking` + `text` blocks) |
| `GET /v1/models` | OpenAI models | ✅ lists model + alias `unsloth-ud-q4_k_xl`, context 262144, output limit 262136 |
| `GET /health` | Strata | ✅ unauthenticated |
| `GET /status`, `/slots`, `/props` | Strata monitor | ✅ busy/queued/phase, slot info, chat template + default sampling |
| `POST /v1/images/generations` | image gen | present but `image_generation: false` on this install — not usable |
| `/load`, `/unload`, `/metrics`, `/prometheus` | admin | present; **kai-rpg must not use load/unload** (Strata Desktop owns the lifecycle) |

### Verified behaviours (live tests)

- **Non-stream chat**: standard OpenAI response shape, plus a Strata extension
  `timings` block (prompt/predict tok/s, draft accept counts).
- **Streaming**: proper SSE (`data:` lines, keep-alive comments, `data: [DONE]`
  terminator). Deltas carry `reasoning_content` separately from `content`.
  Usage arrives in the final chunk.
- **Reasoning model quirks (important for Phase 2)**: the model spends tokens
  thinking before answering. With `max_tokens: 30` the entire budget went to
  `reasoning_content` and `content` was empty (`finish_reason: "length"`).
  Current server-side `thinking_budget: 49152`. kai-rpg must budget output tokens
  generously and decide per-call whether to stream/hide reasoning.
- **Structured output**: `response_format: {"type":"json_schema", ...}` with
  `strict: true` returned exactly schema-valid JSON ✅. Also `json_object`.
  Implementation note from `serve/structured.py`: there is **no grammar-constrained
  decoding** — it prompts once and validates before delivery; a failed generation is
  returned as an *error*, never silently retried. kai-rpg must treat structured
  output failures as retriable errors in its own layer.
- **Cancellation**: disconnecting the HTTP client mid-stream aborts generation
  cleanly; `/health` stayed ok and the immediately following request succeeded ✅.
  (Server tracks outcomes: `stop/length/cancel/disconnect/timeout/error`.)
  Client-side note: an httpx *read timeout* resets on every chunk, so it never fires
  during a healthy long stream — cancellation must be an explicit deadline that
  closes the connection (verified in the smoke test: 3 s deadline → close → server
  healthy and accepting the next request).
- **Concurrency**: two simultaneous requests both completed (serialized through the
  single slot; `queued` visible on `/status`). Fine for kai-rpg background jobs
  (memory extraction), but expect queueing behind interactive generations.
- **Sampling parameters** (from source): `temperature`, `top_p`, `top_k`, `min_p`,
  `frequency_penalty`, `presence_penalty`, `seed`, `logit_bias`, `stop` (multi-stop
  verified live), `ignore_eos` paths. `seed` support gives us deterministic
  unit-testable paths where needed (game RNG stays Python-side regardless).
- **Vision**: model advertises `input_modalities: ["text","image"]`; a separate
  `strata-vision` process handles images (mmproj loaded). Relevant only to Phase 9's
  optional image support.
- **Context**: 262,144 tokens configured (`--max-context 262144`, KV int8).
  Prompt throughput ~50–100 tok/s (prompt cache warm), decode ~22–27 tok/s
  (speculative decoding active). **Plan prompt budgets accordingly** — prefill of a
  30k-token context can take ~5–10 s.

### Management surface (documented, intentionally not used)

`docs/MANAGEMENT_PROTOCOL.md` describes an owner-local stdin/stdout IPC
(`python -m strata_control.management`) for runtime start/stop, model import,
calibration, etc., plus loopback seams on the Node host. **kai-rpg will not use it**:
it requires launching processes inside Strata's private environment and is explicitly
"not a general browser management API". Reading the ready file + OpenAI HTTP is the
stable seam. Revisit only if we ever need to start Strata headless ourselves.

## 4. What does NOT work / limitations

- `/version`, `/api/tags` (Ollama-style), `/v1/capabilities` → 404. Not Ollama.
- Image generation: disabled on this install.
- No grammar-constrained decoding (json_schema is prompt+validate, can fail).
- Single inference slot. The currently loaded model is RAM-heavy (~109 GB of
  126 GB; ~31 GB free) — but this is the **build-phase configuration**: the same
  instance also drives development sessions, and the plan is to load a smaller
  model for everyday play once the build is done, restoring headroom. The
  single-slot queueing behaviour applies regardless of model size, so the
  backpressure advice below stands.
- Ready-file/port/key are per-launch; hardcoding any of them will break.
- The engine is shared with the user's own Strata Desktop session — kai-rpg is a
  polite second client, never the owner of the server lifecycle.
- `/props` chat template is Qwen-family with per-message image handling; tools are
  supported server-side but kai-rpg does not need function calling (we validate all
  AI output ourselves).

## 5. Recommended integration approach (input to Phase 1)

1. **Provider**: `httpx` client, OpenAI Chat Completions over loopback, bearer auth.
   (Not the Responses API — chat completions gives the simplest streaming contract
   and is fully verified.)
2. **Discovery module** (`ai/discovery`):
   - glob `~/.local/state/strata/runtime/app-*.ready.json` → newest ready+alive;
   - match port to a `~/.strata/data/native-instances/*.json` to obtain `api_key`;
   - confirm via `GET /health` + `GET /v1/models`;
   - allow config override (`base_url`, `api_key`, `model`) for future-proofing.
   Read-only access to Strata's files; never write to them.
3. **Streaming**: consume SSE; surface `content` to the UI, keep `reasoning_content`
   in a collapsible "thinking" view or drop it (configurable). Cancellation =
   abort the httpx request (verified safe).
4. **Structured calls** (memory extraction, action interpretation in Phase 6):
   use `json_schema` strict; on validation error, retry once with the error text
   appended, then fail the turn cleanly. Never trust unvalidated JSON.
5. **Token budgeting**: reserve output headroom for reasoning (~512–2k extra for
   short calls); cap prompt context (e.g. 16k–24k) for snappy turns despite the
   262k window.
6. **Backpressure**: check `GET /status` (`busy`, `queued`) before scheduling
   background AI jobs (memory extraction, Phase 7 simulation); defer them while the
   user is generating.

## 6. Acceptance evidence

`tests/integration/test_strata_live.py` (skipped unless `KAI_LIVE=1`) implements the
discovery above and asserts: `/health`, `/v1/models`, a non-streaming completion,
SSE streaming with `[DONE]`, strict `json_schema` structured output, and safe
mid-stream cancellation. Result on 2026-11-27: **6 passed** against the live server
(`KAI_LIVE=1 .venv/bin/pytest tests/integration/test_strata_live.py` → 6 passed in
17.5 s). Strata's own files and installation were only ever read.

"""Discover the running Strata server. Read-only on Strata's files.

Protocol (verified in STRATA_AUDIT.md §2):
1. `~/.local/state/strata/runtime/app-*.ready.json` — newest file whose
   api/model state is "ready" and whose pid is alive;
2. `~/.strata/data/native-instances/*.json` — every config whose `port`
   matches, newest first; several configs can share a port with different
   keys, so candidate keys are probed against `/v1/models` until one
   authenticates;
3. the served model id and context size come from the `/v1/models` answer —
   never hardcoded. A model switch in Strata is just a reconnect.

Config overrides (`config.strata.base_url` [+ `api_key`, `model`]) bypass
discovery entirely.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

import httpx

from ..config import Config
from ..logging_setup import get_logger

_log = get_logger("ai.discovery")

_STATE_DIR_DEFAULT = Path.home() / ".local" / "state" / "strata" / "runtime"
_INSTANCES_DIR_DEFAULT = Path.home() / ".strata" / "data" / "native-instances"


class DiscoveryError(RuntimeError):
    pass


@dataclass(frozen=True)
class StrataEndpoint:
    base_url: str
    api_key: str
    model_id: str
    max_context: int | None = None

    def client(self, timeout: httpx.Timeout | float | None = None) -> httpx.Client:
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        return httpx.Client(base_url=self.base_url, headers=headers, timeout=timeout)


def state_dir() -> Path:
    return Path(os.environ.get("KAI_STRATA_STATE_DIR", _STATE_DIR_DEFAULT))


def instances_dir() -> Path:
    return Path(os.environ.get("KAI_STRATA_INSTANCES_DIR", _INSTANCES_DIR_DEFAULT))


def _live_ready_instances(directory: Path) -> list[dict]:
    """Ready files with live pids, newest first."""
    out: list[tuple[float, dict]] = []
    if not directory.is_dir():
        return []
    for path in directory.glob("app-*.ready.json"):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if data.get("api_state") != "ready" or data.get("model_state") != "ready":
                continue
            os.kill(int(data["pid"]), 0)  # type: ignore[arg-type]
            out.append((path.stat().st_mtime, data))
        except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError):
            continue
    out.sort(key=lambda item: item[0], reverse=True)
    return [data for _, data in out]


def _candidate_keys(directory: Path, port: int) -> list[tuple[float, str]]:
    """(mtime, api_key) for every instance config bound to `port`, newest first."""
    found: list[tuple[float, str]] = []
    if not directory.is_dir():
        return []
    for path in directory.glob("*.json"):
        try:
            conf = json.loads(path.read_text(encoding="utf-8"))
            if conf.get("port") == port and conf.get("api_key"):
                found.append((path.stat().st_mtime, str(conf["api_key"])))
        except (OSError, json.JSONDecodeError):
            continue
    found.sort(key=lambda item: item[0], reverse=True)
    return found


def endpoint_model_choice(payload: dict) -> tuple[str, int | None]:
    """Preferred model id (non-alias) + context size from a /v1/models payload."""
    data = payload.get("data") or []
    if not data:
        raise DiscoveryError("/v1/models returned no models")
    entry = next((m for m in data if not m.get("alias_of")), data[0])
    model_id = str(entry.get("id", ""))
    limit = entry.get("limit") or {}
    ctx = limit.get("context") or entry.get("max_model_len")
    return model_id, int(ctx) if ctx else None


def probe(base_url: str, api_key: str, *, timeout: float = 5.0) -> StrataEndpoint | None:
    """Return the endpoint if (base_url, api_key) authenticates, else None."""
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    try:
        resp = httpx.get(f"{base_url.rstrip('/')}/v1/models", headers=headers, timeout=timeout)
    except httpx.HTTPError:
        return None
    if resp.status_code != 200:
        return None
    try:
        model_id, ctx = endpoint_model_choice(resp.json())
    except (ValueError, KeyError, TypeError, DiscoveryError):
        return None
    return StrataEndpoint(base_url.rstrip("/"), api_key, model_id, ctx)


def discover(
    *,
    state: Path | None = None,
    instances: Path | None = None,
    timeout: float = 5.0,
) -> StrataEndpoint:
    """Find the live Strata server. Raises DiscoveryError if none is usable."""
    state, instances = state or state_dir(), instances or instances_dir()
    ready = _live_ready_instances(state)
    if not ready:
        raise DiscoveryError(f"no ready Strata instance in {state}")
    for entry in ready:
        base_url = str(entry.get("api_url", "")).rstrip("/")
        if not base_url:
            continue
        for _, key in _candidate_keys(instances, int(entry["bound_port"])):
            endpoint = probe(base_url, key, timeout=timeout)
            if endpoint is not None:
                _log.info("discovered Strata at %s serving %s", base_url, endpoint.model_id)
                return endpoint
    raise DiscoveryError(
        f"Strata found on port {ready[0].get('bound_port')} but no api_key authenticated"
    )


def resolve(config: Config, *, timeout: float = 5.0) -> StrataEndpoint:
    """The endpoint to use: explicit config override, else auto-discovery."""
    overrides = config.strata
    if overrides.base_url:
        endpoint = probe(overrides.base_url, overrides.api_key, timeout=timeout)
        if endpoint is None:
            raise DiscoveryError(f"configured base_url {overrides.base_url} did not authenticate")
        if overrides.model:
            endpoint = StrataEndpoint(
                endpoint.base_url, endpoint.api_key, overrides.model, endpoint.max_context
            )
        return endpoint
    return discover(timeout=timeout)

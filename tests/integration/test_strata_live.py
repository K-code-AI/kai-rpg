"""Live smoke test: discover and talk to the local Strata server.

Skipped unless KAI_LIVE=1. This is the Phase 0 acceptance test: it proves
discovery, auth, non-streaming and streaming completions against the real
server. It never writes to Strata's files and never calls lifecycle routes.
"""
from __future__ import annotations

import json
import os
import pathlib
import time

import httpx
import pytest

pytestmark = pytest.mark.live

STATE_DIR = pathlib.Path.home() / ".local" / "state" / "strata" / "runtime"
INSTANCES_DIR = pathlib.Path.home() / ".strata" / "data" / "native-instances"


def discover_strata() -> tuple[str, str, str]:
    """Return (base_url, api_key, model_id) from Strata's ready-file + instance config.

    Several native-instance configs can share one port with different keys, so
    every candidate key for the live port is probed against /v1/models until one
    authenticates (read-only probes; this is how Phase 1 discovery will work too).
    """
    candidates = []
    for ready in STATE_DIR.glob("app-*.ready.json"):
        try:
            data = json.loads(ready.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        if data.get("api_state") == "ready" and data.get("model_state") == "ready":
            try:
                os.kill(int(data["pid"]), 0)
            except (OSError, ValueError, KeyError):
                continue
            candidates.append((ready.stat().st_mtime, data))
    if not candidates:
        raise RuntimeError("no ready Strata instance found")
    data = max(candidates, key=lambda c: c[0])[1]
    base_url = str(data["api_url"])
    port = int(data["bound_port"])
    keys: list[tuple[float, str, str]] = []
    for inst in INSTANCES_DIR.glob("*.json"):
        try:
            conf = json.loads(inst.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        if conf.get("port") == port and conf.get("api_key"):
            keys.append((inst.stat().st_mtime, str(conf["api_key"]),
                         str(conf.get("model_name", ""))))
    keys.sort(key=lambda k: k[0], reverse=True)
    for _, key, model in keys:
        try:
            r = httpx.get(f"{base_url}/v1/models",
                          headers={"Authorization": f"Bearer {key}"}, timeout=5.0)
        except httpx.HTTPError:
            continue
        if r.status_code == 200:
            return base_url, key, model
    raise RuntimeError(f"ready instance on port {port} but no api_key authenticated")


def client() -> tuple[httpx.Client, str]:
    base_url, key, model = discover_strata()
    return (
        httpx.Client(
            base_url=base_url,
            headers={"Authorization": f"Bearer {key}"},
            timeout=httpx.Timeout(120.0, connect=5.0),
        ),
        model,
    )


@pytest.fixture(scope="module")
def strata() -> tuple[httpx.Client, str]:
    if os.environ.get("KAI_LIVE") != "1":
        pytest.skip("set KAI_LIVE=1 to run against the local Strata server")
    c, m = client()
    yield c, m
    c.close()


def test_health(strata):
    c, _ = strata
    r = c.get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok" and body["loaded"]


def test_models(strata):
    c, _ = strata
    r = c.get("/v1/models")
    assert r.status_code == 200
    assert r.json()["data"], "no models served"


def test_completion(strata):
    c, model = strata
    r = c.post(
        "/v1/chat/completions",
        json={
            "model": model,
            "messages": [{"role": "user", "content": "Reply with exactly: PHASE0-OK"}],
            "max_tokens": 400,
            "stream": False,
        },
    )
    assert r.status_code == 200
    msg = r.json()["choices"][0]["message"]
    # reasoning model: answer lands in content after reasoning_content
    assert "PHASE0-OK" in (msg.get("content") or "")


def test_stream(strata):
    c, model = strata
    chunks, done = 0, False
    with c.stream(
        "POST",
        "/v1/chat/completions",
        json={
            "model": model,
            "messages": [{"role": "user", "content": "Count 1 to 5."}],
            "max_tokens": 600,
            "stream": True,
        },
    ) as r:
        assert r.status_code == 200
        for line in r.iter_lines():
            if line.startswith("data: "):
                if line == "data: [DONE]":
                    done = True
                    break
                chunks += 1
    assert chunks > 3 and done


def test_structured(strata):
    c, model = strata
    r = c.post(
        "/v1/chat/completions",
        json={
            "model": model,
            "messages": [
                {"role": "user", "content": "Kaida is a 34 year old engineer from Toronto."}
            ],
            "max_tokens": 600,
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": "person",
                    "strict": True,
                    "schema": {
                        "type": "object",
                        "properties": {
                            "name": {"type": "string"},
                            "age": {"type": "integer"},
                            "city": {"type": "string"},
                        },
                        "required": ["name", "age", "city"],
                        "additionalProperties": False,
                    },
                },
            },
        },
    )
    assert r.status_code == 200
    payload = json.loads(r.json()["choices"][0]["message"]["content"])
    assert payload["name"] == "Kaida" and payload["age"] == 34


def test_cancel_is_safe(strata):
    c, model = strata
    # Simulate a user pressing Stop: consume a few seconds of the stream, then
    # close the connection. (An httpx read timeout resets per chunk, so a
    # deadline is the right tool.) The server must abort and stay healthy.
    started = time.monotonic()
    with httpx.Client(
        base_url=c.base_url, headers=c.headers,
        timeout=httpx.Timeout(30.0, connect=5.0),
    ) as short:
        with short.stream(
            "POST",
            "/v1/chat/completions",
            json={
                "model": model,
                "messages": [{"role": "user", "content": "Write a long essay about rivers."}],
                "max_tokens": 2000,
                "stream": True,
            },
        ) as r:
            assert r.status_code == 200
            for _ in r.iter_text():
                if time.monotonic() - started > 3.0:
                    break  # leave the context: connection closed mid-generation
    time.sleep(1.5)
    assert c.get("/health").status_code == 200  # server survived the disconnect
    follow = c.post(
        "/v1/chat/completions",
        json={"model": model,
              "messages": [{"role": "user", "content": "Say OK"}],
              "max_tokens": 200, "stream": False},
    )
    assert follow.status_code == 200  # engine accepted the next request

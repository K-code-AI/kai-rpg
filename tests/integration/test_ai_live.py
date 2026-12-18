"""Live smoke test: resolve the AI connection and talk to the real endpoint.

Skipped unless KAI_LIVE=1. Works against any configured endpoint — OpenAI,
Anthropic, or an OpenAI-compatible local server — by going through the same
resolve() + make_provider() path the app uses, so both provider families are
covered by one suite.
"""
from __future__ import annotations

import json
import os
import time

import pytest

pytestmark = pytest.mark.live

SKIP_REASON = (
    "set KAI_LIVE=1 and configure an endpoint "
    "(KAI_AI_PROVIDER/KAI_AI_BASE_URL/KAI_AI_API_KEY/KAI_AI_MODEL or "
    "OPENAI_API_KEY / ANTHROPIC_API_KEY)"
)


def live_provider():
    if os.environ.get("KAI_LIVE") != "1":
        pytest.skip(SKIP_REASON)
    from kairpg.ai.connection import make_provider, resolve
    from kairpg.config import load_config

    # Load the real config (~/.config/kai-rpg/config.toml), exactly like the app.
    return make_provider(resolve(load_config()))


@pytest.fixture(scope="module")
def provider():
    yield live_provider()


def test_models(provider):
    served = provider.models()
    assert served, "endpoint served no models"


def test_completion(provider):
    result = provider.chat(
        [{"role": "user", "content": "Reply with exactly: PHASE0-OK"}],
        max_tokens=400,
    )
    # reasoning models may spend tokens before answering; content must carry it
    assert "PHASE0-OK" in result.text


def test_stream(provider):
    chunks = 0
    for chunk in provider.stream_chat(
        [{"role": "user", "content": "Count 1 to 5."}], max_tokens=600
    ):
        if chunk.content:
            chunks += 1
    assert chunks > 3


def test_structured(provider):
    result = provider.chat(
        [{"role": "user", "content": "Kaida is a 34 year old engineer from Toronto."}],
        max_tokens=2000,  # reasoning models burn tokens before the tool JSON
        response_format={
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
    )
    payload = json.loads(result.text)
    # local models may elaborate ("Kaida Arakawa"); the facts must be right
    assert payload["name"].startswith("Kaida") and payload["age"] == 34


def test_cancel_is_safe(provider):
    # Simulate a user pressing Stop: consume a few seconds of the stream, then
    # close the connection. The endpoint must survive and accept the next call.
    started = time.monotonic()
    stream = provider.stream_chat(
        [{"role": "user", "content": "Write a long essay about rivers."}],
        max_tokens=2000,
    )
    for chunk in stream:
        if time.monotonic() - started > 3.0:
            break
    stream.close()
    time.sleep(1.0)
    result = provider.chat(
        [{"role": "user", "content": "Say OK"}], max_tokens=200
    )
    assert result.text.strip()
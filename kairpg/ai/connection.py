"""Resolve the AI backend connection from config + environment.

The app talks to any OpenAI-compatible Chat Completions endpoint (OpenAI
itself, Ollama, vLLM, llama.cpp server, LM Studio, …) or the Anthropic
Messages API. Nothing is Strata-specific any more; a Strata install still
works because it speaks OpenAI Chat Completions.

Precedence (first non-empty wins, per field):

1. ``[ai]`` table in config.toml (provider / base_url / api_key / model);
2. ``KAI_AI_PROVIDER`` / ``KAI_AI_BASE_URL`` / ``KAI_AI_API_KEY`` /
   ``KAI_AI_MODEL`` environment variables;
3. ``ANTHROPIC_API_KEY`` / ``OPENAI_API_KEY`` environment variables — these
   also hint the provider when nothing else says otherwise;
4. legacy ``[strata]`` table (mapped to OpenAI overrides by config.py);
5. built-in defaults: provider "openai", the official API base URLs, and a
   sensible default model. A custom base_url with no model set probes the
   server's /v1/models and takes the first served model, like Strata
   discovery used to.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Mapping

import httpx

from ..config import Config
from ..logging_setup import get_logger

_log = get_logger("ai.connection")

PROVIDERS = ("openai", "anthropic")

DEFAULT_BASE_URLS = {
    "openai": "https://api.openai.com/v1",
    "anthropic": "https://api.anthropic.com",
}

DEFAULT_MODELS = {
    "openai": "gpt-4o-mini",
    "anthropic": "claude-sonnet-4-5",
}


class AIConnectionError(RuntimeError):
    pass


@dataclass(frozen=True)
class AIConnection:
    """Everything a provider needs to reach one endpoint."""

    provider: str          # "openai" | "anthropic"
    base_url: str
    api_key: str = ""
    model: str = ""
    max_context: int | None = None

    def client(self, timeout: httpx.Timeout | float | None = None) -> httpx.Client:
        headers: dict[str, str] = {}
        if self.provider == "anthropic":
            if self.api_key:
                headers["x-api-key"] = self.api_key
            headers["anthropic-version"] = "2023-06-01"
        elif self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return httpx.Client(base_url=self.base_url, headers=headers, timeout=timeout)


def _first_env(*names: str) -> str:
    for name in names:
        value = os.environ.get(name, "").strip()
        if value:
            return value
    return ""


def infer_provider() -> str:
    """Provider hint from the environment; OpenAI-compatible is the default."""
    if os.environ.get("ANTHROPIC_API_KEY", "").strip() and not os.environ.get(
        "OPENAI_API_KEY", ""
    ).strip():
        return "anthropic"
    return "openai"


def list_models(connection: AIConnection, *, timeout: float = 5.0) -> list[str]:
    """Model ids served by the endpoint (both APIs answer GET …/models)."""
    path = "/models" if connection.provider == "openai" else "/v1/models"
    try:
        with connection.client(timeout) as client:
            resp = client.get(path)
            resp.raise_for_status()
            payload = resp.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise AIConnectionError(f"model list failed for {connection.base_url}: {exc}") from exc
    data = payload.get("data") or []
    return [str(m.get("id", "")) for m in data if m.get("id")]


def _auto_model(connection: AIConnection, *, timeout: float = 5.0) -> str:
    """No model configured: probe a custom endpoint, else use the default."""
    if connection.base_url != DEFAULT_BASE_URLS[connection.provider]:
        try:
            served = list_models(connection, timeout=timeout)
        except AIConnectionError:
            served = []
        if served:
            return served[0]
    return DEFAULT_MODELS[connection.provider]


def resolve(config: Config, *, timeout: float = 5.0) -> AIConnection:
    """Build the connection to use: config → env → defaults."""
    ai = config.ai
    provider = (ai.provider or _first_env("KAI_AI_PROVIDER") or infer_provider()).lower()
    if provider not in PROVIDERS:
        raise AIConnectionError(
            f"AI provider must be one of {PROVIDERS}, got {provider!r}"
        )
    base_url = (
        ai.base_url
        or _first_env("KAI_AI_BASE_URL")
        or DEFAULT_BASE_URLS[provider]
    ).rstrip("/")
    api_key = ai.api_key or _first_env("KAI_AI_API_KEY")
    if not api_key:
        api_key = _first_env("ANTHROPIC_API_KEY" if provider == "anthropic"
                             else "OPENAI_API_KEY")
    model = ai.model or _first_env("KAI_AI_MODEL")
    connection = AIConnection(provider, base_url, api_key, model)
    if not model:
        connection = AIConnection(provider, base_url, api_key,
                                  _auto_model(connection, timeout=timeout),
                                  connection.max_context)
    _log.info("AI backend: %s at %s (model %s)", provider, base_url, connection.model)
    return connection


def make_provider(connection: AIConnection):
    """The Provider implementation matching a connection's API family."""
    from .provider import AnthropicProvider, OpenAIProvider

    if connection.provider == "anthropic":
        return AnthropicProvider(connection)
    return OpenAIProvider(connection)
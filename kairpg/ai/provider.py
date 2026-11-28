"""Provider protocol + Strata implementation + mock for tests.

The provider knows nothing about campaigns, characters or turns: it streams
chat completions from whatever model the endpoint reports. Reasoning models
emit `reasoning_content` deltas separately from `content` — the caller
decides what to show. Cancelling = closing the generator (which closes the
connection; verified safe server-side in STRATA_AUDIT.md §3).
"""
from __future__ import annotations

import json
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx

from .discovery import StrataEndpoint


class AIError(RuntimeError):
    pass


@dataclass
class ChatChunk:
    """One streamed delta. Only the fields the model is emitting are set."""

    content: str = ""
    reasoning_content: str = ""
    finish_reason: str | None = None
    usage: dict[str, Any] | None = None


@dataclass
class ChatResult:
    text: str = ""
    reasoning: str = ""
    finish_reason: str | None = None
    usage: dict[str, Any] = field(default_factory=dict)


Message = dict[str, Any]  # {"role": ..., "content": ...}; content may be str or parts


def iter_sse_payloads(lines: Iterable[str]) -> Iterator[dict]:
    """Parse SSE `data:` lines; comments/keep-alives skipped; stops at [DONE]."""
    for line in lines:
        if not line or line.startswith(":"):
            continue
        if not line.startswith("data:"):
            continue
        payload = line[len("data:"):].strip()
        if payload == "[DONE]":
            return
        try:
            parsed = json.loads(payload)
        except json.JSONDecodeError as exc:
            raise AIError(f"malformed SSE payload: {payload[:120]!r}") from exc
        if not isinstance(parsed, dict):
            raise AIError(f"SSE payload is not an object: {payload[:120]!r}")
        yield parsed


class Provider(Protocol):
    """What the rest of the app may rely on. Implementations: Strata, mock."""

    def health(self) -> dict[str, Any]: ...

    def models(self) -> list[str]: ...

    def stream_chat(
        self,
        messages: Sequence[Message],
        *,
        max_tokens: int,
        model: str | None = None,
        temperature: float | None = None,
        stop: Sequence[str] | None = None,
        response_format: dict[str, Any] | None = None,
    ) -> Iterator[ChatChunk]: ...

    def chat(
        self,
        messages: Sequence[Message],
        *,
        max_tokens: int,
        model: str | None = None,
        temperature: float | None = None,
        stop: Sequence[str] | None = None,
        response_format: dict[str, Any] | None = None,
    ) -> ChatResult: ...


class StrataProvider:
    """OpenAI-compatible Chat Completions against a discovered Strata endpoint."""

    def __init__(self, endpoint: StrataEndpoint, *,
                 timeout: httpx.Timeout | None = None):
        self.endpoint = endpoint
        self._timeout = timeout or httpx.Timeout(180.0, connect=5.0)

    def _client(self) -> httpx.Client:
        return self.endpoint.client(self._timeout)

    def health(self) -> dict[str, Any]:
        try:
            with self._client() as client:
                resp = client.get("/health")
                resp.raise_for_status()
                return dict(resp.json())
        except (httpx.HTTPError, ValueError) as exc:
            raise AIError(f"strata health check failed: {exc}") from exc

    def models(self) -> list[str]:
        try:
            with self._client() as client:
                resp = client.get("/v1/models")
                resp.raise_for_status()
                return [str(m["id"]) for m in resp.json()["data"]]
        except (httpx.HTTPError, KeyError, TypeError, ValueError) as exc:
            raise AIError(f"strata model list failed: {exc}") from exc

    def stream_chat(
        self,
        messages: Sequence[Message],
        *,
        max_tokens: int,
        model: str | None = None,
        temperature: float | None = None,
        stop: Sequence[str] | None = None,
        response_format: dict[str, Any] | None = None,
    ) -> Iterator[ChatChunk]:
        payload: dict[str, Any] = {
            "model": model or self.endpoint.model_id,
            "messages": list(messages),
            "max_tokens": max_tokens,
            "stream": True,
        }
        if temperature is not None:
            payload["temperature"] = temperature
        if stop:
            payload["stop"] = list(stop)
        if response_format is not None:
            payload["response_format"] = response_format
        try:
            with self._client() as client, client.stream(
                "POST", "/v1/chat/completions", json=payload
            ) as resp:
                if resp.status_code != 200:
                    body = resp.read().decode("utf-8", errors="replace")
                    raise AIError(f"HTTP {resp.status_code} from strata: {body[:300]}")
                for event in iter_sse_payloads(resp.iter_lines()):
                    choices = event.get("choices") or []
                    choice = choices[0] if choices else {}
                    delta = choice.get("delta") or {}
                    yield ChatChunk(
                        content=str(delta.get("content") or ""),
                        reasoning_content=str(delta.get("reasoning_content") or ""),
                        finish_reason=choice.get("finish_reason"),
                        usage=event.get("usage"),
                    )
        except httpx.HTTPError as exc:
            raise AIError(f"strata request failed: {exc}") from exc

    def chat(
        self,
        messages: Sequence[Message],
        *,
        max_tokens: int,
        model: str | None = None,
        temperature: float | None = None,
        stop: Sequence[str] | None = None,
        response_format: dict[str, Any] | None = None,
    ) -> ChatResult:
        result = ChatResult()
        parts: list[str] = []
        reason_parts: list[str] = []
        for chunk in self.stream_chat(
            messages, max_tokens=max_tokens, model=model,
            temperature=temperature, stop=stop, response_format=response_format,
        ):
            parts.append(chunk.content)
            reason_parts.append(chunk.reasoning_content)
            if chunk.finish_reason is not None:
                result.finish_reason = chunk.finish_reason
            if chunk.usage:
                result.usage = chunk.usage
        result.text = "".join(parts)
        result.reasoning = "".join(reason_parts)
        return result


class MockProvider:
    """Scripted provider for tests. Replies cycle; calls are recorded."""

    def __init__(self, replies: Sequence[str] | None = None):
        self.replies: list[str] = list(replies or ["Mock reply."])
        self.calls: list[dict[str, Any]] = []
        self._next = 0

    def health(self) -> dict[str, Any]:
        return {"status": "ok", "model": "mock", "loaded": True}

    def models(self) -> list[str]:
        return ["mock"]

    def _reply(self) -> str:
        text = self.replies[self._next % len(self.replies)]
        self._next += 1
        return text

    def stream_chat(
        self,
        messages: Sequence[Message],
        *,
        max_tokens: int,
        model: str | None = None,
        temperature: float | None = None,
        stop: Sequence[str] | None = None,
        response_format: dict[str, Any] | None = None,
    ) -> Iterator[ChatChunk]:
        self.calls.append(
            {
                "messages": list(messages),
                "max_tokens": max_tokens,
                "model": model,
                "temperature": temperature,
                "stop": list(stop) if stop else None,
                "response_format": response_format,
            }
        )
        text = self._reply()
        words = text.split(" ")
        for i, word in enumerate(words):
            yield ChatChunk(content=word + (" " if i < len(words) - 1 else ""))
        yield ChatChunk(
            finish_reason="stop",
            usage={"prompt_tokens": 1, "completion_tokens": len(words)},
        )

    def chat(
        self,
        messages: Sequence[Message],
        *,
        max_tokens: int,
        model: str | None = None,
        temperature: float | None = None,
        stop: Sequence[str] | None = None,
        response_format: dict[str, Any] | None = None,
    ) -> ChatResult:
        result = ChatResult()
        parts: list[str] = []
        for chunk in self.stream_chat(
            messages, max_tokens=max_tokens, model=model,
            temperature=temperature, stop=stop, response_format=response_format,
        ):
            parts.append(chunk.content)
            if chunk.finish_reason is not None:
                result.finish_reason = chunk.finish_reason
            if chunk.usage:
                result.usage = chunk.usage
        result.text = "".join(parts)
        return result

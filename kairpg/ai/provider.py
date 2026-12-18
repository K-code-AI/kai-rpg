"""Provider protocol + OpenAI/Anthropic implementations + mock for tests.

The provider knows nothing about campaigns, characters or turns: it streams
chat completions from whatever endpoint the connection points at. Reasoning
models emit reasoning deltas separately from content — the caller decides
what to show. Cancelling = closing the generator (which closes the
connection; safe server-side on every endpoint we target).

- OpenAIProvider: OpenAI Chat Completions. Works with OpenAI itself and any
  compatible server (Ollama, vLLM, llama.cpp, LM Studio, Strata, …).
- AnthropicProvider: Anthropic Messages API. Structured output is delivered
  by forcing a tool call; its JSON input surfaces as the reply text, so the
  engines' JSON parsing works unchanged.
"""
from __future__ import annotations

import json
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx

from .connection import AIConnection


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
    """What the rest of the app may rely on. Implementations: OpenAI,
    Anthropic, mock."""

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


class OpenAIProvider:
    """OpenAI Chat Completions against any compatible endpoint."""

    def __init__(self, connection: AIConnection, *,
                 timeout: httpx.Timeout | None = None):
        self.connection = connection
        self._timeout = timeout or httpx.Timeout(180.0, connect=5.0)

    def _client(self) -> httpx.Client:
        return self.connection.client(self._timeout)

    def health(self) -> dict[str, Any]:
        try:
            with self._client() as client:
                resp = client.get("/models")
                resp.raise_for_status()
                payload = resp.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise AIError(f"openai endpoint health check failed: {exc}") from exc
        return {"status": "ok", "models": len(payload.get("data") or [])}

    def models(self) -> list[str]:
        try:
            with self._client() as client:
                resp = client.get("/models")
                resp.raise_for_status()
                return [str(m["id"]) for m in resp.json()["data"]]
        except (httpx.HTTPError, KeyError, TypeError, ValueError) as exc:
            raise AIError(f"openai endpoint model list failed: {exc}") from exc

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
            "model": model or self.connection.model,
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
                "POST", "/chat/completions", json=payload
            ) as resp:
                if resp.status_code != 200:
                    body = resp.read().decode("utf-8", errors="replace")
                    raise AIError(f"HTTP {resp.status_code} from endpoint: {body[:300]}")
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
            raise AIError(f"openai endpoint request failed: {exc}") from exc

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


ANTHROPIC_STOP_REASONS = {
    "end_turn": "stop",
    "max_tokens": "length",
    "tool_use": "tool_calls",
    "stop_sequence": "stop",
}


class AnthropicProvider:
    """Anthropic Messages API.

    Structured output: a ``response_format`` json_schema is delivered as a
    forced tool call; the tool's JSON input is surfaced as the reply text so
    every engine's JSON parsing works unchanged. Extended-thinking deltas
    (``thinking_delta``) map to ``reasoning_content`` like elsewhere.
    """

    def __init__(self, connection: AIConnection, *,
                 timeout: httpx.Timeout | None = None):
        self.connection = connection
        self._timeout = timeout or httpx.Timeout(180.0, connect=5.0)

    def _client(self) -> httpx.Client:
        return self.connection.client(self._timeout)

    def _messages_path(self) -> str:
        base = self.connection.base_url
        if base.endswith("/v1"):
            base = base[:-3]
        return f"{base}/v1/messages"

    def health(self) -> dict[str, Any]:
        try:
            with self._client() as client:
                resp = client.get("/v1/models")
                resp.raise_for_status()
                payload = resp.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise AIError(f"anthropic endpoint health check failed: {exc}") from exc
        return {"status": "ok", "models": len(payload.get("data") or [])}

    def models(self) -> list[str]:
        try:
            with self._client() as client:
                resp = client.get("/v1/models")
                resp.raise_for_status()
                return [str(m["id"]) for m in resp.json()["data"]]
        except (httpx.HTTPError, KeyError, TypeError, ValueError) as exc:
            raise AIError(f"anthropic endpoint model list failed: {exc}") from exc

    @staticmethod
    def _split_messages(messages: Sequence[Message]) -> tuple[str, list[dict]]:
        system_parts = [str(m.get("content", "")) for m in messages
                        if m.get("role") == "system"]
        conversation = [{"role": m["role"], "content": m["content"]}
                        for m in messages if m.get("role") != "system"]
        return "\n\n".join(p for p in system_parts if p), conversation

    @staticmethod
    def _structured_tool(response_format: dict[str, Any] | None):
        """json_schema response_format → a forced tool with that schema."""
        if not response_format or response_format.get("type") != "json_schema":
            return None, None
        schema_spec = response_format.get("json_schema") or {}
        schema = schema_spec.get("schema")
        if not schema:
            return None, None
        name = str(schema_spec.get("name") or "structured_output")
        tool = {
            "name": name,
            "description": "Return exactly the requested structured data.",
            "input_schema": schema,
        }
        choice = {"type": "tool", "name": name}
        return tool, choice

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
        system, conversation = self._split_messages(messages)
        payload: dict[str, Any] = {
            "model": model or self.connection.model,
            "max_tokens": max_tokens,
            "messages": conversation,
            "stream": True,
        }
        if system:
            payload["system"] = system
        if temperature is not None:
            payload["temperature"] = temperature
        if stop:
            payload["stop_sequences"] = list(stop)
        tool, choice = self._structured_tool(response_format)
        if tool is not None:
            payload["tools"] = [tool]
            payload["tool_choice"] = choice
        try:
            with self._client() as client, client.stream(
                "POST", self._messages_path(), json=payload
            ) as resp:
                if resp.status_code != 200:
                    body = resp.read().decode("utf-8", errors="replace")
                    raise AIError(f"HTTP {resp.status_code} from anthropic: {body[:300]}")
                for event in iter_sse_payloads(resp.iter_lines()):
                    kind = event.get("type")
                    if kind == "content_block_delta":
                        delta = event.get("delta") or {}
                        delta_kind = delta.get("type")
                        if delta_kind == "text_delta":
                            yield ChatChunk(content=str(delta.get("text") or ""))
                        elif delta_kind == "input_json_delta":
                            # structured tool input streams as JSON fragments
                            yield ChatChunk(content=str(delta.get("partial_json") or ""))
                        elif delta_kind == "thinking_delta":
                            yield ChatChunk(reasoning_content=str(delta.get("thinking") or ""))
                    elif kind == "message_delta":
                        delta = event.get("delta") or {}
                        stop_reason = delta.get("stop_reason")
                        yield ChatChunk(
                            finish_reason=ANTHROPIC_STOP_REASONS.get(
                                str(stop_reason), stop_reason
                            ) if stop_reason else None,
                            usage=event.get("usage"),
                        )
        except httpx.HTTPError as exc:
            raise AIError(f"anthropic request failed: {exc}") from exc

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

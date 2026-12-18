import pytest

from kairpg.ai.connection import AIConnection
from kairpg.ai.provider import (
    AIError,
    AnthropicProvider,
    MockProvider,
    OpenAIProvider,
    iter_sse_payloads,
)


def test_sse_parsing_basic():
    lines = [
        ": keep-alive",
        "",
        'data: {"choices": [{"delta": {"content": "Hi"}}]}',
        'data: {"choices": [{"delta": {}, "finish_reason": "stop"}]}',
        "data: [DONE]",
        'data: {"choices": [{"delta": {"content": "never"}}]}',
    ]
    events = list(iter_sse_payloads(lines))
    assert len(events) == 2
    assert events[0]["choices"][0]["delta"]["content"] == "Hi"


def test_sse_malformed_raises():
    with pytest.raises(AIError, match="malformed"):
        list(iter_sse_payloads(['data: {oops']))


def test_sse_non_object_raises():
    with pytest.raises(AIError, match="not an object"):
        list(iter_sse_payloads(["data: [1,2]"]))


class FakeStreamResponse:
    status_code = 200

    def __init__(self, lines):
        self._lines = lines

    def iter_lines(self):
        yield from self._lines

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class FakeClient:
    def __init__(self, lines, url=None):
        self._lines = lines
        self._url = url

    def stream(self, method, url, json=None):
        assert method == "POST"
        if self._url is not None:
            assert url == self._url
        return FakeStreamResponse(self._lines)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def make_openai_provider(monkeypatch, lines) -> OpenAIProvider:
    connection = AIConnection("openai", "http://fake:1", "key", "test-model")
    provider = OpenAIProvider(connection)
    monkeypatch.setattr(provider, "_client", lambda: FakeClient(lines))
    return provider


def make_anthropic_provider(monkeypatch, lines) -> AnthropicProvider:
    connection = AIConnection("anthropic", "http://fake:1", "key", "test-model")
    provider = AnthropicProvider(connection)
    monkeypatch.setattr(
        provider, "_client", lambda: FakeClient(lines, "http://fake:1/v1/messages")
    )
    return provider


OPENAI_STREAM_LINES = [
    'data: {"choices":[{"delta":{"role":"assistant","content":""}}]}',
    'data: {"choices":[{"delta":{"reasoning_content":"th"}}]}',
    'data: {"choices":[{"delta":{"reasoning_content":"inking"}}]}',
    'data: {"choices":[{"delta":{"content":"Hel"}}]}',
    'data: {"choices":[{"delta":{"content":"lo"}}]}',
    'data: {"choices":[{"delta":{},"finish_reason":"stop"}],'
    '"usage":{"completion_tokens":5}}',
    "data: [DONE]",
]


def test_openai_stream_separates_reasoning_from_content(monkeypatch):
    provider = make_openai_provider(monkeypatch, OPENAI_STREAM_LINES)
    chunks = list(provider.stream_chat([{"role": "user", "content": "x"}], max_tokens=100))
    result_text = "".join(c.content for c in chunks)
    result_reasoning = "".join(c.reasoning_content for c in chunks)
    assert result_text == "Hello"
    assert result_reasoning == "thinking"
    assert chunks[-1].finish_reason == "stop"
    assert chunks[-1].usage == {"completion_tokens": 5}


def test_openai_chat_aggregates(monkeypatch):
    provider = make_openai_provider(monkeypatch, OPENAI_STREAM_LINES)
    result = provider.chat([{"role": "user", "content": "x"}], max_tokens=100)
    assert result.text == "Hello"
    assert result.reasoning == "thinking"
    assert result.finish_reason == "stop"


ANTHROPIC_STREAM_LINES = [
    'data: {"type":"message_start","message":{"usage":{"input_tokens":7}}}',
    'data: {"type":"content_block_delta","delta":{"type":"thinking_delta","thinking":"hu"}}',
    'data: {"type":"content_block_delta","delta":{"type":"thinking_delta","thinking":"mm"}}',
    'data: {"type":"content_block_delta","delta":{"type":"text_delta","text":"Hel"}}',
    'data: {"type":"content_block_delta","delta":{"type":"text_delta","text":"lo"}}',
    'data: {"type":"message_delta","delta":{"stop_reason":"end_turn"},"usage":{"output_tokens":5}}',
    'data: {"type":"message_stop"}',
]


def test_anthropic_stream_maps_events(monkeypatch):
    provider = make_anthropic_provider(monkeypatch, ANTHROPIC_STREAM_LINES)
    chunks = list(provider.stream_chat([{"role": "user", "content": "x"}], max_tokens=100))
    result_text = "".join(c.content for c in chunks)
    result_reasoning = "".join(c.reasoning_content for c in chunks)
    assert result_text == "Hello"
    assert result_reasoning == "humm"
    assert chunks[-1].finish_reason == "stop"
    assert chunks[-1].usage == {"output_tokens": 5}


def test_anthropic_chat_aggregates(monkeypatch):
    provider = make_anthropic_provider(monkeypatch, ANTHROPIC_STREAM_LINES)
    result = provider.chat([{"role": "user", "content": "x"}], max_tokens=100)
    assert result.text == "Hello"
    assert result.reasoning == "humm"
    assert result.finish_reason == "stop"


def test_anthropic_structured_output_streams_tool_json(monkeypatch):
    lines = [
        'data: {"type":"content_block_start","content_block":{"type":"tool_use"}}',
        'data: {"type":"content_block_delta","delta":{"type":"input_json_delta",'
        '"partial_json":"{\\"name\\": "}}',
        'data: {"type":"content_block_delta","delta":{"type":"input_json_delta",'
        '"partial_json":"\\"Kaida\\"}"}}',
        'data: {"type":"message_delta","delta":{"stop_reason":"tool_use"}}',
    ]
    provider = make_anthropic_provider(monkeypatch, lines)
    result = provider.chat(
        [{"role": "user", "content": "x"}], max_tokens=100,
        response_format={"type": "json_schema", "json_schema": {
            "name": "person", "schema": {"type": "object"}}},
    )
    assert result.text == '{"name": "Kaida"}'
    assert result.finish_reason == "tool_calls"


def test_anthropic_splits_system_message():
    system, conversation = AnthropicProvider._split_messages([
        {"role": "system", "content": "you are a narrator"},
        {"role": "user", "content": "hi"},
        {"role": "assistant", "content": "hello"},
    ])
    assert system == "you are a narrator"
    assert [m["role"] for m in conversation] == ["user", "assistant"]


def test_mock_provider_cycles_and_records():
    provider = MockProvider(replies=["one two", "three"])
    first = provider.chat([{"role": "user", "content": "a"}], max_tokens=10, temperature=0.7)
    second = provider.chat([{"role": "user", "content": "b"}], max_tokens=20)
    assert first.text == "one two"
    assert second.text == "three"
    assert provider.calls[0]["temperature"] == 0.7
    assert provider.calls[1]["max_tokens"] == 20
    assert provider.health()["status"] == "ok"
    assert provider.models() == ["mock"]


def test_mock_stream_can_be_cancelled_midway():
    provider = MockProvider(replies=["a b c d e f"])
    stream = provider.stream_chat([], max_tokens=10)
    collected = []
    for chunk in stream:
        collected.append(chunk.content)
        if len(collected) == 2:
            break
    stream.close()
    assert "".join(collected).strip() == "a b"
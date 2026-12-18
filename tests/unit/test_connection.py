import pytest

from kairpg.ai import connection
from kairpg.ai.connection import (
    AIConnection,
    AIConnectionError,
    DEFAULT_BASE_URLS,
    infer_provider,
    list_models,
    make_provider,
    resolve,
)
from kairpg.ai.provider import AnthropicProvider, MockProvider, OpenAIProvider
from kairpg.config import Config


class FakeResponse:
    def __init__(self, status_code, payload):
        self.status_code = status_code
        self._payload = payload

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code != 200:
            raise connection.httpx.HTTPError(str(self.status_code))


MODELS_PAYLOAD = {"data": [{"id": "first-model"}, {"id": "second-model"}]}


def cfg(**ai) -> Config:
    from kairpg.config import AIConfig

    return Config(config_path=None, data_dir=None, ai=AIConfig(**ai))


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for name in ("KAI_AI_PROVIDER", "KAI_AI_BASE_URL", "KAI_AI_API_KEY",
                 "KAI_AI_MODEL", "OPENAI_API_KEY", "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(name, raising=False)


def test_defaults_are_openai_with_default_url():
    conn = resolve(cfg())
    assert conn.provider == "openai"
    assert conn.base_url == DEFAULT_BASE_URLS["openai"]
    assert conn.model == "gpt-4o-mini"  # default base_url → default model


def test_config_overrides_win():
    conn = resolve(cfg(provider="anthropic", base_url="http://x:1", api_key="k",
                       model="m"))
    assert (conn.provider, conn.base_url, conn.api_key, conn.model) == (
        "anthropic", "http://x:1", "k", "m")


def test_env_provider_and_key(monkeypatch):
    monkeypatch.setenv("KAI_AI_PROVIDER", "anthropic")
    monkeypatch.setenv("KAI_AI_API_KEY", "env-key")
    conn = resolve(cfg())
    assert conn.provider == "anthropic"
    assert conn.api_key == "env-key"
    assert conn.base_url == DEFAULT_BASE_URLS["anthropic"]
    assert conn.model == "claude-sonnet-4-5"


def test_anthropic_env_key_infers_provider(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant")
    conn = resolve(cfg())
    assert conn.provider == "anthropic"
    assert conn.api_key == "sk-ant"


def test_openai_env_key_is_default_provider(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-oai")
    conn = resolve(cfg())
    assert conn.provider == "openai"
    assert conn.api_key == "sk-oai"


def test_config_beats_env(monkeypatch):
    monkeypatch.setenv("KAI_AI_API_KEY", "env")
    conn = resolve(cfg(api_key="cfg"))
    assert conn.api_key == "cfg"


def test_custom_base_url_probes_first_model(monkeypatch):
    monkeypatch.setattr(
        connection, "list_models",
        lambda conn, timeout=5.0: ["served-model"],
    )
    conn = resolve(cfg(base_url="http://local:1234/v1"))
    assert conn.model == "served-model"


def test_custom_base_url_probe_failure_falls_back(monkeypatch):
    def boom(conn, timeout=5.0):
        raise AIConnectionError("no")

    monkeypatch.setattr(connection, "list_models", boom)
    conn = resolve(cfg(base_url="http://local:1234/v1"))
    assert conn.model == "gpt-4o-mini"


def test_bad_provider_raises():
    with pytest.raises(AIConnectionError, match="provider"):
        resolve(cfg(provider="gemini"))


def test_infer_provider():
    assert infer_provider() == "openai"


def test_list_models_uses_provider_path(monkeypatch):
    seen = {}

    def fake_get(path):
        seen["path"] = path
        return FakeResponse(200, MODELS_PAYLOAD)

    class FakeClient:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def get(self, path):
            return fake_get(path)

    monkeypatch.setattr(AIConnection, "client",
                        lambda self, timeout=None: FakeClient())
    conn = AIConnection("openai", "http://x:1")
    assert list_models(conn) == ["first-model", "second-model"]
    assert seen["path"] == "/models"

    conn_a = AIConnection("anthropic", "https://api.anthropic.com")
    assert list_models(conn_a) == ["first-model", "second-model"]
    assert seen["path"] == "/v1/models"


def test_make_provider_dispatch():
    assert isinstance(make_provider(AIConnection("openai", "http://x:1")),
                      OpenAIProvider)
    assert isinstance(make_provider(AIConnection("anthropic", "http://x:1")),
                      AnthropicProvider)


def test_connection_client_headers():
    openai_client = AIConnection("openai", "http://x:1", api_key="k").client()
    assert openai_client.headers["Authorization"] == "Bearer k"
    anthro_client = AIConnection("anthropic", "http://x:1", api_key="k").client()
    assert anthro_client.headers["x-api-key"] == "k"
    assert anthro_client.headers["anthropic-version"] == "2023-06-01"
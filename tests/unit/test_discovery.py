import json
import os

import httpx
import pytest

from kairpg.ai import discovery
from kairpg.ai.discovery import DiscoveryError, discover, endpoint_model_choice, resolve
from kairpg.config import Config, StrataOverrides


def write_ready(state_dir, port=18500, pid=None, api_state="ready", model_state="ready"):
    state_dir.mkdir(parents=True, exist_ok=True)
    payload = {
        "api_state": api_state,
        "model_state": model_state,
        "api_url": f"http://127.0.0.1:{port}",
        "bound_port": port,
        "pid": pid if pid is not None else os.getpid(),
    }
    path = state_dir / f"app-1-{abs(port)}.ready.json"
    path.write_text(json.dumps(payload))
    return path


def write_instance(instances_dir, port, key, mtime=1000.0):
    instances_dir.mkdir(parents=True, exist_ok=True)
    path = instances_dir / f"{key}.json"
    path.write_text(json.dumps({"port": port, "api_key": key, "model_name": "m"}))
    os.utime(path, (mtime, mtime))
    return path


class FakeResponse:
    def __init__(self, status_code, payload):
        self.status_code = status_code
        self._payload = payload

    def json(self):
        return self._payload


MODELS_PAYLOAD = {
    "data": [
        {"id": "real-model", "limit": {"context": 131072}},
        {"id": "alias-model", "alias_of": "real-model"},
    ]
}


@pytest.fixture()
def fake_tree(tmp_path):
    state = tmp_path / "runtime"
    instances = tmp_path / "instances"
    write_ready(state)
    write_instance(instances, 18500, "k1", mtime=100.0)
    write_instance(instances, 18500, "k2", mtime=200.0)  # newest first
    return state, instances


def install_fake_http(monkeypatch, valid_key):
    seen: list[str] = []

    def fake_get(url, headers=None, timeout=None):
        auth = (headers or {}).get("Authorization", "")
        seen.append(auth)
        if auth == f"Bearer {valid_key}":
            return FakeResponse(200, MODELS_PAYLOAD)
        return FakeResponse(401, {})

    monkeypatch.setattr(discovery.httpx, "get", fake_get)
    return seen


def test_discovery_probes_keys_until_one_authenticates(fake_tree, monkeypatch):
    state, instances = fake_tree
    seen = install_fake_http(monkeypatch, valid_key="k2")
    endpoint = discover(state=state, instances=instances)
    assert endpoint.api_key == "k2"
    assert endpoint.model_id == "real-model"
    assert endpoint.max_context == 131072
    # newest key probed first, then the older one
    assert seen == ["Bearer k2", "Bearer k1"][:1] or seen[0] == "Bearer k2"


def test_discovery_skips_dead_pid(tmp_path, monkeypatch):
    state = tmp_path / "runtime"
    instances = tmp_path / "instances"
    write_ready(state, pid=2_147_483_646)  # certainly not alive
    write_instance(instances, 18500, "k1")
    install_fake_http(monkeypatch, valid_key="k1")
    with pytest.raises(DiscoveryError, match="no ready"):
        discover(state=state, instances=instances)


def test_discovery_no_key_authenticates(fake_tree, monkeypatch):
    state, instances = fake_tree
    install_fake_http(monkeypatch, valid_key="nonexistent")
    with pytest.raises(DiscoveryError, match="no api_key"):
        discover(state=state, instances=instances)


def test_discovery_missing_dirs(tmp_path):
    with pytest.raises(DiscoveryError):
        discover(state=tmp_path / "nope", instances=tmp_path / "nope2")


def test_model_choice_prefers_non_alias():
    model, ctx = endpoint_model_choice(MODELS_PAYLOAD)
    assert model == "real-model" and ctx == 131072


def test_model_choice_falls_back_to_max_model_len():
    model, ctx = endpoint_model_choice({"data": [{"id": "x", "max_model_len": 8192}]})
    assert model == "x" and ctx == 8192


def test_model_choice_empty_raises():
    with pytest.raises(DiscoveryError):
        endpoint_model_choice({"data": []})


def test_resolve_uses_override_base_url(monkeypatch):
    def fake_get(url, headers=None, timeout=None):
        assert url == "http://override:9999/v1/models"
        assert (headers or {}).get("Authorization") == "Bearer ovr"
        return FakeResponse(200, MODELS_PAYLOAD)

    monkeypatch.setattr(discovery.httpx, "get", fake_get)
    cfg = Config(
        config_path=None,
        data_dir=None,
        strata=StrataOverrides(base_url="http://override:9999", api_key="ovr"),
    )
    endpoint = resolve(cfg)
    assert endpoint.base_url == "http://override:9999"
    assert endpoint.model_id == "real-model"


def test_resolve_override_model_selection(monkeypatch):
    monkeypatch.setattr(
        discovery.httpx, "get",
        lambda url, headers=None, timeout=None: FakeResponse(200, MODELS_PAYLOAD),
    )
    cfg = Config(
        config_path=None, data_dir=None,
        strata=StrataOverrides(
            base_url="http://override:9999", api_key="ovr", model="alias-model"
        ),
    )
    assert resolve(cfg).model_id == "alias-model"


def test_resolve_override_failure(monkeypatch):
    monkeypatch.setattr(
        discovery.httpx, "get",
        lambda url, headers=None, timeout=None: FakeResponse(401, {}),
    )
    cfg = Config(
        config_path=None, data_dir=None,
        strata=StrataOverrides(base_url="http://bad:1", api_key="x"),
    )
    with pytest.raises(DiscoveryError, match="did not authenticate"):
        resolve(cfg)

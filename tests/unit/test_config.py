from pathlib import Path

import pytest

from kairpg.config import ConfigError, StrataOverrides, default_config_path, load_config


def test_defaults_without_file(tmp_path, monkeypatch):
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    cfg = load_config(tmp_path / "missing.toml")
    assert cfg.strata == StrataOverrides()
    assert cfg.db_path.name == "kai.db"
    assert cfg.log_dir.name == "logs"


def test_xdg_defaults(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    assert default_config_path() == tmp_path / "cfg" / "kai-rpg" / "config.toml"
    cfg = load_config()
    assert cfg.data_dir == tmp_path / "data" / "kai-rpg"


def test_parses_strata_overrides(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text(
        '[strata]\nbase_url = "http://127.0.0.1:19000"\napi_key = "abc"\nmodel = "x"\n'
    )
    cfg = load_config(path)
    assert cfg.strata.base_url == "http://127.0.0.1:19000"
    assert cfg.strata.api_key == "abc"
    assert cfg.strata.model == "x"


def test_data_dir_override(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text(f'data_dir = "{tmp_path / "elsewhere"}"\n')
    cfg = load_config(path)
    assert cfg.data_dir == tmp_path / "elsewhere"


def test_broken_toml_raises(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text("[strata\nnonsense")
    with pytest.raises(ConfigError):
        load_config(path)


def test_bad_strata_section_raises(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text('strata = "not a table"\n')
    with pytest.raises(ConfigError):
        load_config(path)


def test_memory_defaults(tmp_path):
    cfg = load_config(tmp_path / "missing.toml")
    assert cfg.memory.recall_max_tokens == 500
    assert cfg.memory.extract_turns == 8
    assert cfg.memory.extract_max_memories == 6


def test_memory_parses_and_sanitizes(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text(
        "[memory]\nrecall_max_tokens = 300\nextract_turns = 0\n"
        'extract_max_memories = "nope"\n'
    )
    cfg = load_config(path)
    assert cfg.memory.recall_max_tokens == 300
    assert cfg.memory.extract_turns == 8      # 0 falls back to default
    assert cfg.memory.extract_max_memories == 6  # garbage falls back


def test_bad_memory_section_raises(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text("memory = 5\n")
    with pytest.raises(ConfigError):
        load_config(path)


def test_world_config(tmp_path):
    assert load_config(tmp_path / "missing.toml").world.max_tokens == 400
    path = tmp_path / "config.toml"
    path.write_text("[world]\nmax_tokens = 250\n")
    assert load_config(path).world.max_tokens == 250

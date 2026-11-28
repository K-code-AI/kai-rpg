"""Application configuration.

TOML is user-edited and read-only for the app (stdlib `tomllib` reads only).
Anything the app owns lives in SQLite or JSON under the data dir, never here.

File layout (all optional; defaults work with zero configuration):

    ~/.config/kai-rpg/config.toml
        [strata]
        base_url = ""   # override auto-discovery, e.g. "http://127.0.0.1:18500"
        api_key  = ""   # only needed with base_url and key auth
        model    = ""   # "" = whatever Strata is currently serving

        # data_dir = "~/some/other/place"   # app data root
"""
from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass
from pathlib import Path

APP_NAME = "kai-rpg"


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class StrataOverrides:
    """Optional overrides for the Strata connection. Empty = auto-discover."""

    base_url: str = ""
    api_key: str = ""
    model: str = ""


@dataclass(frozen=True)
class Config:
    config_path: Path
    data_dir: Path
    strata: StrataOverrides = StrataOverrides()

    @property
    def db_path(self) -> Path:
        return self.data_dir / "kai.db"

    @property
    def log_dir(self) -> Path:
        return self.data_dir / "logs"


def _xdg(var: str, default: Path) -> Path:
    raw = os.environ.get(var, "").strip()
    return Path(raw).expanduser() if raw else default


def default_config_path() -> Path:
    return _xdg("XDG_CONFIG_HOME", Path.home() / ".config") / APP_NAME / "config.toml"


def default_data_dir() -> Path:
    return _xdg("XDG_DATA_HOME", Path.home() / ".local" / "share") / APP_NAME


def load_config(path: Path | None = None) -> Config:
    """Read config.toml if present; missing file is fine (all defaults)."""
    cfg_path = Path(path).expanduser() if path else default_config_path()
    data_dir = default_data_dir()
    overrides = StrataOverrides()
    if cfg_path.is_file():
        try:
            with cfg_path.open("rb") as fh:
                raw = tomllib.load(fh)
        except (OSError, tomllib.TOMLDecodeError) as exc:
            raise ConfigError(f"cannot read {cfg_path}: {exc}") from exc
        strata_raw = raw.get("strata", {})
        if not isinstance(strata_raw, dict):
            raise ConfigError(f"[strata] in {cfg_path} must be a table")
        overrides = StrataOverrides(
            base_url=str(strata_raw.get("base_url", "")).strip(),
            api_key=str(strata_raw.get("api_key", "")).strip(),
            model=str(strata_raw.get("model", "")).strip(),
        )
        if raw_data := raw.get("data_dir"):
            data_dir = Path(str(raw_data)).expanduser()
    return Config(config_path=cfg_path, data_dir=data_dir, strata=overrides)

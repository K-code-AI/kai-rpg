"""Application configuration.

TOML is user-edited and read-only for the app (stdlib `tomllib` reads only).
Anything the app owns lives in SQLite or JSON under the data dir, never here.

File layout (all optional; defaults work with zero configuration):

    ~/.config/kai-rpg/config.toml
        [ai]
        provider = ""   # "openai" | "anthropic" | "" = infer (env key, else openai)
        base_url = ""   # e.g. "https://api.openai.com/v1", "http://localhost:11434/v1"
        api_key  = ""   # falls back to OPENAI_API_KEY / ANTHROPIC_API_KEY env vars
        model    = ""   # "" = auto (first served model, or a sensible default)

        # Legacy: a [strata] table still works as OpenAI-compatible overrides.

        [story]
        style = "novel"  # novel | roleplay | cinematic | minimal | rpg

        [budgets]
        max_prompt_tokens = 8192   # context sent to the model each turn
        max_output_tokens = 1500   # room for reply + reasoning headroom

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
class AIConfig:
    """AI backend connection. Empty fields fall back to env vars and defaults.

    provider: "openai" (any OpenAI Chat Completions endpoint — OpenAI itself,
    Ollama, vLLM, llama.cpp, LM Studio, …) or "anthropic" (Messages API).
    """

    provider: str = ""
    base_url: str = ""
    api_key: str = ""
    model: str = ""


@dataclass(frozen=True)
class StoryConfig:
    style: str = "novel"          # fallback only: campaigns lock their own style
    suggestions: bool = True      # offer two suggested actions after each turn


@dataclass(frozen=True)
class BudgetConfig:
    max_prompt_tokens: int = 8192
    max_output_tokens: int = 1500


@dataclass(frozen=True)
class MemoryConfig:
    """Phase 4 knobs: how much recall to inject and how extraction behaves."""

    recall_max_tokens: int = 500      # budget for the recall block in the prompt
    extract_turns: int = 8            # recent messages considered per extraction
    extract_max_memories: int = 6     # cap on candidates per extraction run
    auto_extract: bool = True         # extract memories automatically after turns
    auto_accept: bool = True          # store them without a review click (delete
                                      # any time in the Memories dialog)


@dataclass(frozen=True)
class GenerationConfig:
    scenario_max_tokens: int = 3000
    world_max_tokens: int = 5000


@dataclass(frozen=True)
class MechanicsConfig:
    """Autonomous rules: AI-suggested stat/inventory changes apply themselves
    after each turn (still re-validated by pure-Python mechanics). The Undo
    button is the safety net; the Rules dialog stays the audit trail."""

    auto_apply: bool = True


@dataclass(frozen=True)
class WorldConfig:
    """Phase 5 knob: budget for the authored-world block in the prompt."""

    max_tokens: int = 400


@dataclass(frozen=True)
class SimulationConfig:
    """Phase 7 knobs: how often we check for due ticks and tick output budget.

    Auto-ticking is opt-in per campaign (the sim_clock.enabled flag); this
    section only bounds the background machinery.
    """

    check_seconds: int = 60        # how often the UI timer looks for due clocks
    max_output_tokens: int = 500   # output budget for one tick's structured call


@dataclass(frozen=True)
class Config:
    config_path: Path
    data_dir: Path
    ai: AIConfig = AIConfig()
    story: StoryConfig = StoryConfig()
    budgets: BudgetConfig = BudgetConfig()
    memory: MemoryConfig = MemoryConfig()
    mechanics: MechanicsConfig = MechanicsConfig()
    generation: GenerationConfig = GenerationConfig()
    world: WorldConfig = WorldConfig()
    simulation: SimulationConfig = SimulationConfig()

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
    ai = AIConfig()
    story = StoryConfig()
    mechanics = MechanicsConfig()
    generation = GenerationConfig()
    budgets = BudgetConfig()
    memory = MemoryConfig()
    world = WorldConfig()
    simulation = SimulationConfig()
    if cfg_path.is_file():
        try:
            with cfg_path.open("rb") as fh:
                raw = tomllib.load(fh)
        except (OSError, tomllib.TOMLDecodeError) as exc:
            raise ConfigError(f"cannot read {cfg_path}: {exc}") from exc
        ai_raw = raw.get("ai", {})
        if not isinstance(ai_raw, dict):
            raise ConfigError(f"[ai] in {cfg_path} must be a table")
        provider = str(ai_raw.get("provider", "")).strip().lower()
        if provider and provider not in ("openai", "anthropic"):
            raise ConfigError(
                f"[ai] provider in {cfg_path} must be 'openai' or 'anthropic', "
                f"got {provider!r}"
            )
        ai = AIConfig(
            provider=provider,
            base_url=str(ai_raw.get("base_url", "")).strip(),
            api_key=str(ai_raw.get("api_key", "")).strip(),
            model=str(ai_raw.get("model", "")).strip(),
        )
        # Legacy [strata] table: still honoured as OpenAI-compatible overrides
        # for configs written before the AI layer went endpoint-generic.
        strata_raw = raw.get("strata", {})
        if not isinstance(strata_raw, dict):
            raise ConfigError(f"[strata] in {cfg_path} must be a table")
        if strata_raw:
            ai = AIConfig(
                provider=ai.provider or "openai",
                base_url=ai.base_url or str(strata_raw.get("base_url", "")).strip(),
                api_key=ai.api_key or str(strata_raw.get("api_key", "")).strip(),
                model=ai.model or str(strata_raw.get("model", "")).strip(),
            )
        story_raw = raw.get("story", {})
        if not isinstance(story_raw, dict):
            raise ConfigError(f"[story] in {cfg_path} must be a table")
        suggestions = story_raw.get("suggestions")
        if style := story_raw.get("style"):
            story = StoryConfig(style=str(style).strip(),
                                suggestions=StoryConfig.suggestions
                                if suggestions is None else bool(suggestions))
        elif suggestions is not None:
            story = StoryConfig(suggestions=bool(suggestions))
        budgets_raw = raw.get("budgets", {})
        if not isinstance(budgets_raw, dict):
            raise ConfigError(f"[budgets] in {cfg_path} must be a table")
        budgets = BudgetConfig(
            max_prompt_tokens=_positive_int(
                budgets_raw.get("max_prompt_tokens"), BudgetConfig.max_prompt_tokens
            ),
            max_output_tokens=_positive_int(
                budgets_raw.get("max_output_tokens"), BudgetConfig.max_output_tokens
            ),
        )
        memory_raw = raw.get("memory", {})
        if not isinstance(memory_raw, dict):
            raise ConfigError(f"[memory] in {cfg_path} must be a table")
        memory = MemoryConfig(
            recall_max_tokens=_positive_int(
                memory_raw.get("recall_max_tokens"), MemoryConfig.recall_max_tokens
            ),
            extract_turns=_positive_int(
                memory_raw.get("extract_turns"), MemoryConfig.extract_turns
            ),
            extract_max_memories=_positive_int(
                memory_raw.get("extract_max_memories"), MemoryConfig.extract_max_memories
            ),
            auto_extract=MemoryConfig.auto_extract if memory_raw.get(
                "auto_extract") is None else bool(memory_raw["auto_extract"]),
            auto_accept=MemoryConfig.auto_accept if memory_raw.get(
                "auto_accept") is None else bool(memory_raw["auto_accept"]),
        )
        mechanics_raw = raw.get("mechanics", {})
        if not isinstance(mechanics_raw, dict):
            raise ConfigError(f"[mechanics] in {cfg_path} must be a table")
        if mechanics_raw.get("auto_apply") is not None:
            mechanics = MechanicsConfig(auto_apply=bool(mechanics_raw["auto_apply"]))

        generation_raw = raw.get("generation", {})
        if not isinstance(generation_raw, dict):
            raise ConfigError(f"[generation] in {cfg_path} must be a table")
        generation = GenerationConfig(
            scenario_max_tokens=_positive_int(
                generation_raw.get("scenario_max_tokens"),
                GenerationConfig.scenario_max_tokens),
            world_max_tokens=_positive_int(
                generation_raw.get("world_max_tokens"),
                GenerationConfig.world_max_tokens),
        )

        world_raw = raw.get("world", {})
        if not isinstance(world_raw, dict):
            raise ConfigError(f"[world] in {cfg_path} must be a table")
        world = WorldConfig(
            max_tokens=_positive_int(world_raw.get("max_tokens"), WorldConfig.max_tokens)
        )
        sim_raw = raw.get("simulation", {})
        if not isinstance(sim_raw, dict):
            raise ConfigError(f"[simulation] in {cfg_path} must be a table")
        simulation = SimulationConfig(
            check_seconds=_positive_int(
                sim_raw.get("check_seconds"), SimulationConfig.check_seconds
            ),
            max_output_tokens=_positive_int(
                sim_raw.get("max_output_tokens"), SimulationConfig.max_output_tokens
            ),
        )
        if raw_data := raw.get("data_dir"):
            data_dir = Path(str(raw_data)).expanduser()
    return Config(
        config_path=cfg_path,
        data_dir=data_dir,
        ai=ai,
        story=story,
        budgets=budgets,
        memory=memory,
        mechanics=mechanics,
        generation=generation,
        world=world,
        simulation=simulation,
    )


def _positive_int(value: object, default: int) -> int:
    """Accept a positive int from TOML; otherwise keep the default (never crash)."""
    try:
        parsed = int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default
    return parsed if parsed > 0 else default

"""Application entry point."""
from __future__ import annotations

import argparse
import sys
from collections.abc import Callable
from pathlib import Path

from ..ai.discovery import resolve
from ..ai.provider import Provider, StrataProvider
from ..config import Config, ConfigError, load_config
from ..core.campaigns import CampaignService
from ..core.story import ConversationService, StoryService, TurnBudgets
from ..engines.character.persona import make_cast_provider
from ..engines.character.service import CharacterService
from ..engines.mechanics.changes import StateChangeService
from ..engines.mechanics.service import DiceService, MechanicsService
from ..engines.memory.recall import make_recall_provider
from ..engines.memory.service import MemoryService
from ..engines.simulation.scheduler import TurnSlot
from ..engines.simulation.service import SimulationService, TickRunner
from ..engines.world.prompt import make_world_provider
from ..engines.world.service import WorldService
from ..logging_setup import get_logger, setup_logging
from ..storage.db import open_database
from ..storage.repositories import (
    CampaignRepository,
    CharacterRepository,
    ConversationRepository,
    MechanicsRepository,
    MemoryRepository,
    SimRepository,
    WorldRepository,
    ScenarioLibraryRepository,)


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="kai-rpg", description="Kai-RPG story engine")
    parser.add_argument("--config", type=Path, default=None, help="path to config.toml")
    parser.add_argument("--verbose", action="store_true", help="INFO logging on console")
    parser.add_argument("--offline", action="store_true", help="skip the Strata status check")
    return parser


def make_provider_factory(config: Config) -> Callable[[], Provider]:
    """Fresh StrataProvider per use; picks up model switches automatically."""

    def factory() -> Provider:
        return StrataProvider(resolve(config))

    return factory


def make_story_factory(
    config: Config,
    conversations: ConversationService,
    cast_provider: Callable[[int], str] | None = None,
    recall_provider: Callable[[int, str], str] | None = None,
    world_provider: Callable[[int, str], str] | None = None,
) -> Callable[[], StoryService]:
    """Build a fresh StoryService on demand.

    Resolving the endpoint per turn is what makes a model switch in Strata a
    no-op for us: the next turn simply talks to whatever is now served."""

    def factory() -> StoryService:
        endpoint = resolve(config)
        provider = StrataProvider(endpoint)
        budgets = TurnBudgets(
            max_prompt_tokens=config.budgets.max_prompt_tokens,
            max_output_tokens=config.budgets.max_output_tokens,
        )
        return StoryService(
            provider, conversations, budgets, cast_provider, recall_provider, world_provider
        )

    return factory


def _quiet_platform_logs() -> None:
    """Qt's Wayland/QPA categories spam 'Trying to disable ... ut 0x0 is
    focused' on every focus change. The messages are harmless platform noise;
    silence them unless the developer already configured QT_LOGGING_RULES."""
    import os

    os.environ.setdefault(
        "QT_LOGGING_RULES", "qt.wayland.*=false;qt.qpa.*=false;qt.waylandclient.*=false"
    )


def main(argv: list[str] | None = None) -> int:
    _quiet_platform_logs()
    args = build_arg_parser().parse_args(argv)
    try:
        config: Config = load_config(args.config)
    except ConfigError as exc:
        print(f"config error: {exc}", file=sys.stderr)
        return 2

    setup_logging(config, verbose=args.verbose)
    log = get_logger("main")

    conn = open_database(config.db_path)
    service = CampaignService(CampaignRepository(conn))
    conversations = ConversationService(ConversationRepository(conn))
    characters = CharacterService(CharacterRepository(conn))
    memories = MemoryService(MemoryRepository(conn))
    worlds = WorldService(WorldRepository(conn))
    mechanics_repo = MechanicsRepository(conn)
    mechanics = MechanicsService(mechanics_repo)
    dice = DiceService(mechanics_repo)

    def resolve_cast_member(campaign_id: int, name: str) -> int | None:
        for member in characters.cast_for(campaign_id):
            if member.name.casefold() == name.strip().casefold():
                return member.id
        return None

    changes = StateChangeService(mechanics_repo, mechanics, resolve_cast_member)
    cast_provider = make_cast_provider(characters)
    recall_provider = make_recall_provider(
        memories, characters, max_tokens=config.memory.recall_max_tokens
    )
    world_provider = make_world_provider(
        worlds, service, max_tokens=config.world.max_tokens
    )
    story_factory = make_story_factory(
        config, conversations, cast_provider, recall_provider, world_provider
    )

    sim_repo = SimRepository(conn)
    sims = SimulationService(sim_repo, memories, service)
    turn_slot = TurnSlot()

    def make_tick_runner():
        endpoint = resolve(config)
        return TickRunner(
            StrataProvider(endpoint), sims, sim_repo,
            world_provider=world_provider,
            cast_names=lambda cid: [c.name for c in characters.cast_for(cid)],
            conversations=conversations,
        )

    from PySide6.QtWidgets import QApplication  # import late: CLI stays Qt-free

    from .main_window import MainWindow

    app = QApplication.instance() or QApplication(sys.argv[:1])
    # QSettings() resolves its file from org/app name — set them BEFORE any
    # theme read, or the saved dark-mode choice lives in another file.
    app.setApplicationName("Kai-RPG")
    app.setOrganizationName("K-AI")
    app.setProperty("kairpg_base_font", app.font())
    from .theme import apply_saved_theme
    apply_saved_theme(app)
    from ..core.creator import CampaignCreator
    from ..core.undo import UndoService
    provider_factory = make_provider_factory(config)
    window = MainWindow(
        service, config, story_factory, conversations, characters,
        memories=memories, provider_factory=provider_factory,
        worlds=worlds, changes=changes, dice_service=dice,
        sims=sims, runner_factory=make_tick_runner, turn_slot=turn_slot,
        connection=conn,
        creator=CampaignCreator(service, worlds, characters),
        undo=UndoService(conn),
        scenario_library=ScenarioLibraryRepository(conn),
    )
    window.show()
    if not args.offline:
        window.check_strata()
    log.info("kai-rpg started; data dir %s", config.data_dir)
    code = app.exec()
    conn.close()
    return code


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())

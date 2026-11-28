"""Live world-aware turn against the real Strata model. KAI_LIVE=1."""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

import pytest

pytestmark = pytest.mark.live


@pytest.fixture()
def live_ctx():
    if os.environ.get("KAI_LIVE") != "1":
        pytest.skip("set KAI_LIVE=1 to run against the local Strata server")
    from kairpg.ai.discovery import resolve
    from kairpg.ai.provider import StrataProvider
    from kairpg.config import Config, StrataOverrides
    from kairpg.core.campaigns import CampaignService
    from kairpg.core.story import ConversationService, StoryService, TurnBudgets
    from kairpg.engines.world.prompt import make_world_provider
    from kairpg.engines.world.service import WorldService
    from kairpg.storage.db import open_database
    from kairpg.storage.repositories import (
        CampaignRepository,
        ConversationRepository,
        WorldRepository,
    )

    tmp = Path(tempfile.mkdtemp())
    conn = open_database(tmp / "live.db")
    campaigns = CampaignService(CampaignRepository(conn))
    conversations = ConversationService(ConversationRepository(conn))
    worlds = WorldService(WorldRepository(conn))
    campaign = campaigns.create("Live World")
    endpoint = resolve(Config(config_path=tmp / "c.toml", data_dir=tmp,
                              strata=StrataOverrides()))

    def build() -> StoryService:
        return StoryService(
            StrataProvider(endpoint), conversations, TurnBudgets(2500, 900),
            world_provider=make_world_provider(worlds, campaigns, max_tokens=400),
        )

    yield build, campaigns, worlds, campaign
    conn.close()


def test_real_turn_honors_world_lore(live_ctx):
    from kairpg.core.story import TurnCommitted

    build, campaigns, worlds, campaign = live_ctx
    world = worlds.create(
        "Zephulon", genre="desert fantasy", tone="austere",
        description="A realm where water is currency.",
    )
    worlds.add_entry(world.id, "item", "storm flask",
                     summary="a sealed vial that holds drinking water")
    campaigns.assign_world(campaign.id, world.id)

    events = list(build().run_turn(
        campaign.id,
        "I offer a stranger my storm flask. What is it and why does he stare?",
        "minimal",
    ))
    committed = [e for e in events if isinstance(e, TurnCommitted)]
    assert committed, f"no commit; events={[type(e).__name__ for e in events]}"
    text = committed[0].text.lower()
    # the world lore said a storm flask holds water; the reply should reflect that
    assert "water" in text, f"world lore did not reach the reply: {text!r}"

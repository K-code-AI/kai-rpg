"""Live character-aware turn against the real Strata model. Skipped unless KAI_LIVE=1."""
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
    from kairpg.engines.character.persona import make_cast_provider
    from kairpg.engines.character.service import CharacterService
    from kairpg.storage.db import open_database
    from kairpg.storage.repositories import (
        CampaignRepository,
        CharacterRepository,
        ConversationRepository,
    )

    tmp = Path(tempfile.mkdtemp())
    conn = open_database(tmp / "live.db")
    campaigns = CampaignService(CampaignRepository(conn))
    characters = CharacterService(CharacterRepository(conn))
    conversations = ConversationService(ConversationRepository(conn))
    campaign = campaigns.create("Live Cast")
    endpoint = resolve(Config(config_path=tmp / "c.toml", data_dir=tmp,
                              strata=StrataOverrides()))
    budgets = TurnBudgets(max_prompt_tokens=2048, max_output_tokens=900)

    def build() -> StoryService:
        return StoryService(StrataProvider(endpoint), conversations, budgets,
                            cast_provider=make_cast_provider(characters))

    yield build, campaigns, characters, conversations, campaign
    conn.close()


def test_real_turn_with_cast_uses_the_character(live_ctx):
    from kairpg.core.story import TurnCommitted

    build, _campaigns, characters, conversations, campaign = live_ctx
    characters.create(
        "Grimbold",
        role="companion",
        personality="gruff but loyal",
        speech="short gruff sentences",
    )
    characters.add_to_campaign(campaign.id, characters.list()[0].id)

    events = list(build().run_turn(
        campaign.id,
        "(Grimbold, introduce yourself to me in one short line.)",
        "roleplay",
    ))
    committed = [e for e in events if isinstance(e, TurnCommitted)]
    assert committed, f"no commit; events={[type(e).__name__ for e in events]}"
    assert "grimbold" in committed[0].text.lower(), (
        f"the model ignored the cast persona: {committed[0].text!r}"
    )

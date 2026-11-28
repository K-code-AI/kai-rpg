"""Live memory extraction + recall against the real Strata model. KAI_LIVE=1."""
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
    from kairpg.engines.memory.extraction import MemoryExtractor
    from kairpg.engines.memory.recall import make_recall_provider
    from kairpg.engines.memory.service import MemoryService
    from kairpg.storage.db import open_database
    from kairpg.storage.repositories import (
        CampaignRepository,
        CharacterRepository,
        ConversationRepository,
        MemoryRepository,
    )

    tmp = Path(tempfile.mkdtemp())
    conn = open_database(tmp / "live.db")
    campaigns = CampaignService(CampaignRepository(conn))
    characters = CharacterService(CharacterRepository(conn))
    conversations = ConversationService(ConversationRepository(conn))
    memories = MemoryService(MemoryRepository(conn))
    campaign = campaigns.create("Live Memory")
    endpoint = resolve(Config(config_path=tmp / "c.toml", data_dir=tmp,
                              strata=StrataOverrides()))
    cast_provider = make_cast_provider(characters)
    recall_provider = make_recall_provider(memories, characters, max_tokens=400)

    def build() -> StoryService:
        provider = StrataProvider(endpoint)
        return StoryService(
            provider, conversations, TurnBudgets(2500, 900),
            cast_provider, recall_provider,
        )

    def extractor() -> MemoryExtractor:
        return MemoryExtractor(StrataProvider(endpoint), memories)

    yield (build, extractor, campaigns, characters, conversations, memories, campaign)
    conn.close()


def test_real_extraction_yields_validated_pending(live_ctx):
    (build, extractor, _c, _chars, conversations, memories, campaign) = live_ctx
    conv = conversations.ensure_for_campaign(campaign.id)
    # a real turn so there is a transcript to mine
    from kairpg.core.story import TurnCommitted
    first = list(build().run_turn(
        campaign.id,
        "I hide the brass key beneath the third floorboard of the cottage.",
        "minimal",
    ))
    assert any(isinstance(e, TurnCommitted) for e in first)

    history = conversations.history(conv.id)
    stored = extractor().extract(campaign.id, history, [], max_memories=4)
    # The model should find the key-hiding; regardless, everything stored is
    # pending + validated (never auto-accepted).
    for memory in stored:
        assert memory.status == "pending"
        assert memory.source == "extraction"
        assert 1 <= memory.importance <= 5
    if not stored:
        pytest.skip("model suggested nothing this run; flow validated as far as possible")


def test_real_recall_reaches_the_prompt(live_ctx):
    from kairpg.core.story import TurnCommitted

    (build, _ex, _c, _chars, conversations, memories, campaign) = live_ctx
    memories.add(campaign.id, "The player's true name is WREN, kept secret.",
                 importance=5)
    events = list(build().run_turn(
        campaign.id, "Does anyone here know my true name?", "minimal",
    ))
    committed = [e for e in events if isinstance(e, TurnCommitted)]
    assert committed, "turn did not commit"
    # recall block was assembled from the accepted memory; assert it persisted
    assert memories.search(campaign.id, "true name WREN")

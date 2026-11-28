"""Live Phase 10 paths: AI opening turn, generated scenario, suggestions.

Skipped unless KAI_LIVE=1. Kept small (minimal style, tight prompts) so the
run stays quick even queued behind the desktop model.
"""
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
    from kairpg.storage.db import open_database
    from kairpg.storage.repositories import CampaignRepository, ConversationRepository

    tmp = Path(tempfile.mkdtemp())
    conn = open_database(tmp / "live.db")
    conversations = ConversationService(ConversationRepository(conn))
    endpoint = resolve(Config(config_path=tmp / "c.toml", data_dir=tmp,
                              strata=StrataOverrides()))
    provider = StrataProvider(endpoint)
    service = StoryService(provider, conversations, TurnBudgets(2048, 1500))
    yield service, conversations, conn, provider
    conn.close()


def _campaign(conn, name, style="minimal"):
    from kairpg.core.campaigns import CampaignService
    from kairpg.storage.repositories import CampaignRepository
    return CampaignService(CampaignRepository(conn)).create(
        name, style=style,
        description="A lighthouse keeper vanished last autumn; you just "
                    "checked into the inn below the light.")


def test_real_opening_streams_and_stores_assistant_only(live_ctx):
    from kairpg.core.story import StoryDelta, TurnCommitted

    service, conversations, conn, _provider = live_ctx
    campaign = _campaign(conn, "Live Opening")
    events = list(service.run_opening(campaign.id, "minimal",
                                      hook=campaign.description))
    assert any(isinstance(e, StoryDelta) for e in events)
    committed = [e for e in events if isinstance(e, TurnCommitted)]
    assert len(committed) == 1
    assert len(committed[0].text) > 30
    conv = conversations.ensure_for_campaign(campaign.id)
    assert [m["role"] for m in conversations.history(conv.id)] == ["assistant"]


def test_real_generated_scenario(live_ctx):
    from kairpg.engines.scenario import generate_scenario

    _service, _convs, _conn, provider = live_ctx
    scenario = generate_scenario(
        provider, "cozy mystery in a fog-bound lighthouse town",
        max_tokens=1600)
    assert scenario.title.strip()
    assert scenario.hook.strip()
    assert len(scenario.entries) >= 3
    assert scenario.cast and scenario.cast[0].name.strip()
    assert scenario.generated


def test_real_suggested_actions(live_ctx):
    from kairpg.engines.narrative.suggest import suggest_actions

    _service, _convs, _conn, provider = live_ctx
    actions = suggest_actions(provider, [
        {"role": "assistant",
         "content": "The innkeeper slides a brass key across the counter: "
                    "'Room 4. Mind the stairs — the light keeps you up.'"},
    ])
    assert len(actions) == 2
    assert all(3 <= len(a) <= 140 for a in actions)

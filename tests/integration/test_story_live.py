"""Live end-to-end story turn against the real AI endpoint.

Skipped unless KAI_LIVE=1. Proves connection resolve -> provider -> StoryService
-> DB commit works against the actual reasoning model (uses the minimal style
and a modest prompt so it stays quick even when queued behind the desktop).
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
        pytest.skip("set KAI_LIVE=1 and point KAI_AI_* / API-key env vars at an endpoint")
    from kairpg.ai.connection import make_provider, resolve
    from kairpg.config import AIConfig, Config
    from kairpg.core.campaigns import CampaignService
    from kairpg.core.story import ConversationService, StoryService, TurnBudgets
    from kairpg.storage.db import open_database
    from kairpg.storage.repositories import CampaignRepository, ConversationRepository

    tmp = Path(tempfile.mkdtemp())
    conn = open_database(tmp / "live.db")
    campaign = CampaignService(CampaignRepository(conn)).create("Live Turn")
    conversations = ConversationService(ConversationRepository(conn))
    endpoint = resolve(Config(config_path=tmp / "c.toml", data_dir=tmp,
                              ai=AIConfig()))
    provider = make_provider(endpoint)
    service = StoryService(provider, conversations, TurnBudgets(2048, 900))
    yield service, conversations, campaign, provider
    conn.close()


def test_real_turn_streams_and_persists(live_ctx):
    from kairpg.core.story import StoryDelta, TurnCommitted

    service, conversations, campaign, _provider = live_ctx
    events = list(service.run_turn(
        campaign.id,
        "I light a lantern and look around the empty room.",
        "minimal",
    ))
    committed = [e for e in events if isinstance(e, TurnCommitted)]
    deltas = [e for e in events if isinstance(e, StoryDelta)]
    assert committed, f"no commit; events={[type(e).__name__ for e in events]}"
    assert committed[0].text.strip()
    assert deltas, "expected streamed deltas"

    history = conversations.history(conversations.ensure_for_campaign(campaign.id).id)
    assert [m["role"] for m in history] == ["user", "assistant"]
    assert history[1]["content"] == committed[0].text
    assert history[1]["style"] == "minimal"


def test_second_real_turn_has_context(live_ctx):
    from kairpg.core.story import TurnCommitted

    service, conversations, campaign, _provider = live_ctx
    first = list(service.run_turn(campaign.id, "Remember the codeword: ORCHID.", "minimal"))
    assert any(isinstance(e, TurnCommitted) for e in first)
    second = list(service.run_turn(campaign.id, "What codeword did I just give you?", "minimal"))
    assert any(isinstance(e, TurnCommitted) for e in second)

    history = conversations.history(conversations.ensure_for_campaign(campaign.id).id)
    assert [m["role"] for m in history] == ["user", "assistant", "user", "assistant"]
    # the second reply, streamed with the first turn in context, should recall it
    answer = history[3]["content"].lower()
    assert "orchid" in answer, f"model did not recall context from turn 1: {answer!r}"

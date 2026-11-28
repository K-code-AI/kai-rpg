"""Live simulation tick against the real Strata model. KAI_LIVE=1."""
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
    from kairpg.core.story import ConversationService
    from kairpg.engines.memory.service import MemoryService
    from kairpg.engines.simulation.service import SimulationService, TickRunner
    from kairpg.storage.db import open_database
    from kairpg.storage.repositories import (
        CampaignRepository,
        ConversationRepository,
        MemoryRepository,
        SimRepository,
    )

    tmp = Path(tempfile.mkdtemp())
    conn = open_database(tmp / "live.db")
    campaigns = CampaignService(CampaignRepository(conn))
    conversations = ConversationService(ConversationRepository(conn))
    memories = MemoryService(MemoryRepository(conn))
    sim_repo = SimRepository(conn)
    sims = SimulationService(sim_repo, memories, campaigns)
    endpoint = resolve(Config(config_path=tmp / "c.toml", data_dir=tmp,
                              strata=StrataOverrides()))

    def runner() -> TickRunner:
        return TickRunner(StrataProvider(endpoint), sims, sim_repo,
                          conversations=conversations)

    yield runner, sims, sim_repo, memories, conversations, campaigns
    conn.close()


def test_real_tick_proposes_valid_pending_events(live_ctx):
    runner, sims, sim_repo, memories, conversations, campaigns = live_ctx
    campaign = campaigns.create("Live Simulation")
    sims.configure(campaign.id, story_time="2026-01-01T18:00", tick_minutes=120)

    stored = runner().tick(campaign.id)

    # Whatever the model proposed passed Pydantic validation, and the clock
    # advanced exactly one tick.
    assert len(stored) <= 3
    assert all(row["status"] == "pending" for row in stored)
    clock = sims.clock(campaign.id)
    assert clock["story_time"] == "2026-01-01T20:00"
    assert clock["tick_count"] == 1

    if stored:
        # nothing is canon before approval
        assert memories.list(campaign.id, status="accepted") == []
        event = stored[0]
        memory_id = sims.approve(event["id"])
        memory = memories.get(memory_id)
        assert memory.kind == "event" and memory.source == "simulation"
        assert memory.status == "accepted"
    else:
        # an honest quiet tick is valid too; approve path exercised below with
        # a hand-made row so the queue mechanics are still covered live-adjacent
        row = sim_repo.add_event(campaign.id, 1, "Manual audit row.", 2)
        assert sims.approve(row["id"])

"""Live state-change suggestion against the real Strata model. KAI_LIVE=1."""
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
    from kairpg.engines.character.service import CharacterService
    from kairpg.engines.mechanics.changes import StateChangeService
    from kairpg.engines.mechanics.service import MechanicsService
    from kairpg.engines.mechanics.suggest import StateChangeSuggester
    from kairpg.storage.db import open_database
    from kairpg.storage.repositories import (
        CampaignRepository,
        CharacterRepository,
        ConversationRepository,
        MechanicsRepository,
    )

    tmp = Path(tempfile.mkdtemp())
    conn = open_database(tmp / "live.db")
    campaigns = CampaignService(CampaignRepository(conn))
    conversations = ConversationService(ConversationRepository(conn))
    characters = CharacterService(CharacterRepository(conn))
    mrepo = MechanicsRepository(conn)
    mechanics = MechanicsService(mrepo)

    def resolve_member(campaign_id, name):
        for member in characters.cast_for(campaign_id):
            if member.name.casefold() == name.strip().casefold():
                return member.id
        return None

    changes = StateChangeService(mrepo, mechanics, resolve_member)
    endpoint = resolve(Config(config_path=tmp / "c.toml", data_dir=tmp,
                              strata=StrataOverrides()))

    def suggester() -> StateChangeSuggester:
        return StateChangeSuggester(StrataProvider(endpoint), changes)

    yield suggester, mechanics, characters, conversations, campaigns, changes
    conn.close()


def test_real_suggestions_are_validated_and_pending(live_ctx):
    suggester, mechanics, characters, conversations, campaigns, changes = live_ctx
    campaign = campaigns.create("Live Mechanics")
    vex = characters.create("Vex")
    characters.add_to_campaign(campaign.id, vex.id)
    conv = conversations.ensure_for_campaign(campaign.id)
    conversations.commit_turn(
        conv.id, "t1",
        "Vex lifts the heavy iron key from the altar and pockets it; his hands shake.",
        "narration", "novel",
    )

    stored = suggester().suggest(
        campaign.id, conversations.history(conv.id), ["Vex"]
    )
    # whatever the model proposed, it passed Pydantic validation and landed
    # as pending — never applied.
    for change in stored:
        assert change.op in ("stat_set", "stat_delta", "item_add", "item_remove",
                             "item_quantity")
    pending = changes.pending(campaign.id)
    assert len(pending) == len(stored)
    if stored:
        assert mechanics.items(campaign.id) == []  # nothing applied automatically
        # applying the first suggestion through the service works end-to-end
        first = pending[-1]
        change = changes.apply_pending(first["id"])
        assert change.op  # applied without validation errors

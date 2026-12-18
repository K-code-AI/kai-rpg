"""Campaign creation from a scenario: the wizard's write path.

One call assembles everything a new campaign needs: the campaign row (with
its LOCKED style), the scenario's world with seed lore entries, and the
starting cast. The story's opening turn is the UI's job (StoryService.
run_opening) so streaming stays where streaming belongs.
"""
from __future__ import annotations

from ..engines.character.service import CharacterService
from ..engines.scenario import Scenario, ScenarioCast
from ..engines.world.service import WorldService
from ..logging_setup import get_logger
from .campaigns import Campaign, CampaignService

_log = get_logger("core.creator")


class CampaignCreator:
    def __init__(
        self,
        campaigns: CampaignService,
        worlds: WorldService | None,
        characters: CharacterService | None,
    ):
        self._campaigns = campaigns
        self._worlds = worlds
        self._characters = characters

    def create(
        self,
        name: str,
        style: str,
        scenario: Scenario,
        cast: list[ScenarioCast] | None = None,
    ) -> Campaign:
        """Campaign + world + cast in one go. Campaign creation is the one
        moment where the player is still authoring, so direct writes are fine
        (no AI output lands here unreviewed — the wizard showed everything)."""
        campaign = self._campaigns.create(name, description=scenario.hook,
                                          style=style)
        try:
            if scenario.world_name and self._worlds is not None:
                world = self._worlds.create(
                    name=scenario.world_name,
                    genre=scenario.genre,
                    tone=scenario.tone,
                    description=scenario.description,
                )
                for entry in scenario.entries:
                    self._worlds.add_entry(world.id, entry.kind, entry.name,
                                           entry.summary)
                self._campaigns.assign_world(campaign.id, world.id)
            if self._characters is not None:
                for member in (cast if cast is not None else scenario.cast):
                    if not member.name.strip():
                        continue
                    persona_field = ("motivations" if member.role == "player"
                                     else "personality")
                    character = self._characters.create(
                        member.name, member.role,
                        **{persona_field: member.persona,
                           "portrait": member.portrait,
                           **member.extra_fields})
                    self._characters.add_to_campaign(campaign.id,
                                                     character.id)
        except Exception:
            # Leave no half-built campaign behind.
            _log.exception("campaign creation failed; removing %s", campaign.id)
            self._campaigns.delete(campaign.id)
            raise
        _log.info("created campaign %s (style=%s, scenario=%s)",
                  campaign.name, style, scenario.key)
        return self._campaigns.get(campaign.id)  # fresh: carries world_id

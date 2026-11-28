"""Render the campaign's world into the story system prompt.

Worlds are authored canon: a header (genre/tone/description) plus lore
entries, FTS-matched ones first, truncated to a token budget. A campaign with
no world gets "" (prompt unchanged).
"""
from __future__ import annotations

from collections.abc import Callable

from ...core.campaigns import CampaignError, CampaignService
from ...logging_setup import get_logger
from .model import World, WorldEntry
from .service import WorldService

_log = get_logger("engines.world.prompt")

APPROX_CHARS_PER_TOKEN = 4  # same heuristic as narrative.context


def build_world_block(
    worlds: WorldService,
    campaign: CampaignService,
    campaign_id: int,
    player_text: str,
    *,
    max_tokens: int = 400,
) -> str:
    try:
        row = campaign.get(campaign_id)
    except CampaignError:
        return ""
    if row.world_id is None:
        return ""
    world = worlds.get(row.world_id)

    budget = max_tokens * APPROX_CHARS_PER_TOKEN
    header_bits = [f"WORLD — {world.name}"]
    flavor = "; ".join(x for x in (world.genre, f"tone: {world.tone}" if world.tone else "") if x)
    if flavor:
        header_bits[0] += f" ({flavor})"
    lines = [header_bits[0]]
    used = len(lines[0])
    if world.description:
        line = world.description
        if used + len(line) + 1 <= budget:
            lines.append(line)
            used += len(line) + 1

    entries = worlds.list_entries(world.id)
    if entries:
        matched_ids = {e.id for e in worlds.search_entries(world.id, player_text)}
        ordered = sorted(entries, key=lambda e: (e.id not in matched_ids, e.kind, e.name))
        lines.append("Lore:")
        used += len("Lore:")
        for entry in ordered:
            line = f"- [{entry.kind}] {entry.name}"
            if entry.summary:
                line += f": {entry.summary}"
            if used + len(line) + 1 > budget:
                break
            lines.append(line)
            used += len(line) + 1

    return "\n".join(lines)


def make_world_provider(
    worlds: WorldService,
    campaign: CampaignService,
    *,
    max_tokens: int = 400,
) -> Callable[[int, str], str]:
    def world_provider(campaign_id: int, player_text: str) -> str:
        return build_world_block(
            worlds, campaign, campaign_id, player_text, max_tokens=max_tokens
        )

    return world_provider

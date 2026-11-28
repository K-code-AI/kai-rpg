"""Recall: assemble accepted memories into the story system prompt.

Layout (empty sections are omitted):

    MEMORY — accepted canon, never contradict it:
    - <campaign-wide memories>

    What <Character> remembers (private; do not reveal unless they choose to):
    - <that character's personal memories>

Isolation: a personal memory only ever appears under its own character, and
only when that character is in the campaign's cast.
"""
from __future__ import annotations

from collections.abc import Callable

from ...logging_setup import get_logger
from ..character.service import CharacterService
from .model import Memory
from .service import MemoryService

_log = get_logger("engines.memory.recall")

APPROX_CHARS_PER_TOKEN = 4  # same heuristic as narrative.context
_SEARCH_LIMIT = 8


def _ordered(campaign_memories: list[Memory], hits: list[Memory]) -> list[Memory]:
    """Pinned first, then search hits (bm25 order), then the rest by importance."""
    ordered: list[Memory] = []
    seen: set[int] = set()
    for memory in campaign_memories:
        if memory.pinned and memory.id not in seen:
            ordered.append(memory)
            seen.add(memory.id)
    for memory in hits:
        if memory.id not in seen:
            ordered.append(memory)
            seen.add(memory.id)
    for memory in campaign_memories:
        if memory.id not in seen:
            ordered.append(memory)
            seen.add(memory.id)
    return ordered


def build_recall_block(
    memories: MemoryService,
    characters: CharacterService,
    campaign_id: int,
    player_text: str,
    *,
    max_tokens: int = 500,
) -> str:
    accepted = memories.list(campaign_id, status="accepted")
    hits = memories.search(campaign_id, player_text, limit=_SEARCH_LIMIT)
    hit_ids = {m.id for m in hits}

    sections: list[str] = []
    budget = max_tokens * APPROX_CHARS_PER_TOKEN
    used = 0

    campaign_mem = [m for m in accepted if m.character_id is None]
    campaign_ordered = _ordered(
        campaign_mem, [m for m in hits if m.character_id is None]
    )
    if campaign_ordered:
        header = "MEMORY — accepted canon, never contradict it:"
        lines = [header]
        for memory in campaign_ordered:
            line = f"- {memory.content}"
            if used + len(line) + 1 > budget:
                break
            lines.append(line)
            used += len(line) + 1
        if len(lines) > 1:
            sections.append("\n".join(lines))

    cast = characters.cast_for(campaign_id)
    cast_ids = {c.id: c.name for c in cast}
    for character_id, name in cast_ids.items():
        personal = [m for m in accepted if m.character_id == character_id]
        if not personal:
            continue
        personal_ordered = _ordered(
            personal, [m for m in hits if m.character_id == character_id]
        )
        lines = [f"What {name} remembers (private; reveal only if {name} chooses):"]
        for memory in personal_ordered:
            line = f"- {memory.content}"
            if used + len(line) + 1 > budget:
                break
            lines.append(line)
            used += len(line) + 1
        if len(lines) > 1:
            sections.append("\n".join(lines))

    return "\n\n".join(sections)


def make_recall_provider(
    memories: MemoryService,
    characters: CharacterService,
    *,
    max_tokens: int = 500,
) -> Callable[[int, str], str]:
    def recall_provider(campaign_id: int, player_text: str) -> str:
        return build_recall_block(
            memories, characters, campaign_id, player_text, max_tokens=max_tokens
        )

    return recall_provider

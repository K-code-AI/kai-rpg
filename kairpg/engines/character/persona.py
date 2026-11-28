"""Render characters into the narrative system prompt.

The critical rule: a character's persona embeds **only that character's own
knowledge**. The caller passes knowledge already filtered per character (via
`CharacterService.knowledge_for`), so cross-character leakage is impossible by
construction.
"""
from __future__ import annotations

from collections.abc import Callable

from .model import Character
from ...logging_setup import get_logger

_log = get_logger("engines.character.persona")


def make_cast_provider(character_service) -> Callable[[int], str]:
    """Return cast_provider(campaign_id) -> cast_block for the story prompt.

    Each cast character's persona embeds ONLY their own knowledge (via
    `character_service.knowledge_for`), so isolation holds at the prompt edge.
    """

    def cast_provider(campaign_id: int) -> str:
        cast = character_service.cast_for(campaign_id)
        pairs = [
            (character, [fact.fact for fact in character_service.knowledge_for(character.id)])
            for character in cast
        ]
        return cast_block(pairs)

    return cast_provider

_FIELD_LABELS = (
    ("personality", "Personality"),
    ("appearance", "Appearance"),
    ("speech", "Speech"),
    ("motivations", "Motivations"),
    ("goals", "Goals"),
    ("fears", "Fears"),
    ("background", "Background"),
    ("emotional_state", "Currently feeling"),
)


def persona_block(character: Character, knowledge: list[str]) -> str:
    lines = [f"{character.name} ({character.role})"]
    for attr, label in _FIELD_LABELS:
        value = getattr(character, attr).strip()
        if value:
            lines.append(f"  {label}: {value}")
    facts = [f.strip() for f in knowledge if f and f.strip()]
    if facts:
        lines.append("  Knows: " + "; ".join(facts))
    else:
        lines.append("  Knows: (nothing notable yet)")
    return "\n".join(lines)


def cast_block(cast_with_knowledge: list[tuple[Character, list[str]]]) -> str:
    """System-prompt section describing the cast present in the scene.

    `cast_with_knowledge` is a list of (character, that-character's-facts).
    Returns "" for an empty cast so the prompt is unchanged when no characters
    are defined.
    """
    if not cast_with_knowledge:
        return ""
    blocks = [persona_block(char, facts) for char, facts in cast_with_knowledge]
    header = (
        "CAST (play each with a distinct voice; never reveal what a character "
        "does not know):"
    )
    return header + "\n" + "\n\n".join(blocks)

"""Narrative styles: one registry, model-agnostic instructions.

Each style contributes the system prompt for a story turn. Instructions avoid
model-specific tricks (any model can be loaded in Strata); tuning knobs that
are model-specific belong in config, not here.
"""
from __future__ import annotations

from dataclasses import dataclass


class UnknownStyle(KeyError):
    pass


@dataclass(frozen=True)
class NarrativeStyle:
    id: str
    name: str
    instructions: str


_NOVEL = NarrativeStyle(
    id="novel",
    name="Novel",
    instructions=(
        "You are the narrator of an interactive novel. Write in polished prose: "
        "scene, atmosphere, and consequence. Play every character the player "
        "meets, each with a distinct voice. End each reply at a natural beat "
        "where the player can act; never narrate the player's actions, words, "
        "or decisions."
    ),
)

_ROLEPLAY = NarrativeStyle(
    id="roleplay",
    name="Roleplay",
    instructions=(
        "You are a roleplay partner in an interactive story. Reply primarily "
        "with dialogue and reactive description from the point of view of the "
        "characters the player interacts with. Keep replies conversational in "
        "length, react honestly in character, and leave clear openings for the "
        "player. Never speak or act for the player's character."
    ),
)

_CINEMATIC = NarrativeStyle(
    id="cinematic",
    name="Cinematic",
    instructions=(
        "You are the director of an interactive film. Describe scenes visually "
        "and energetically: framing, motion, sound, tension. Favor strong "
        "verbs and concrete images over introspection. Cut to the next beat "
        "promptly and stop where the player can choose what happens next. "
        "Never narrate the player's actions or decisions."
    ),
)

_MINIMAL = NarrativeStyle(
    id="minimal",
    name="Minimal",
    instructions=(
        "You are the narrator of an interactive story with a spare, minimal "
        "style. Reply in a few short sentences at most: plain words, no "
        "purple prose, no filler. State only what changes in the scene and "
        "what the player now faces. Never narrate the player's actions."
    ),
)

_RPG = NarrativeStyle(
    id="rpg",
    name="RPG",
    instructions=(
        "You are the game master of a tabletop-style RPG told in text. "
        "Describe outcomes concretely: what happens, who reacts, what the "
        "player can do next. Be consistent with established facts, inventory, "
        "and world rules. Do not invent dice results; when the outcome of an "
        "uncertain action is not yet decided, describe the attempt and its "
        "tension, not a resolved success. Never narrate the player's actions."
    ),
)

STYLES: dict[str, NarrativeStyle] = {
    style.id: style for style in (_NOVEL, _ROLEPLAY, _CINEMATIC, _MINIMAL, _RPG)
}

DEFAULT_STYLE_ID = "novel"


def get_style(style_id: str) -> NarrativeStyle:
    try:
        return STYLES[style_id]
    except KeyError as exc:
        raise UnknownStyle(
            f"unknown narrative style {style_id!r}; choose from "
            f"{', '.join(STYLES)}"
        ) from exc

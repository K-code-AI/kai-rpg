"""Campaign scenarios: starting worlds for the New Campaign wizard.

Three hand-written presets, a blank slate, and an AI generator that turns a
one-line brief into the same Scenario shape (strict json_schema + Pydantic,
one retry). Creating from a scenario lives in core.creator.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, Field, ValidationError

from ..ai.provider import AIError, Provider
from ..logging_setup import get_logger

_log = get_logger("engines.scenario")


@dataclass(frozen=True)
class ScenarioEntry:
    kind: str          # ENTRY_KINDS from engines.world.model
    name: str
    summary: str


@dataclass(frozen=True)
class ScenarioCast:
    name: str
    role: str          # player | npc | companion
    persona: str       # one-line personality hook


@dataclass(frozen=True)
class Scenario:
    key: str
    title: str
    tagline: str
    world_name: str = ""
    genre: str = ""
    tone: str = ""
    description: str = ""
    hook: str = ""     # premise line the opening turn must honor
    entries: tuple[ScenarioEntry, ...] = ()
    cast: tuple[ScenarioCast, ...] = ()
    generated: bool = False


BLANK = Scenario(
    key="blank",
    title="Blank slate",
    tagline="Start from nothing — build the world as the story discovers it.",
)

PRESETS: tuple[Scenario, ...] = (
    Scenario(
        key="ashfall",
        title="Ashfall",
        tagline="Gothic dark fantasy: a dying kingdom's last lit city.",
        world_name="Ashfall",
        genre="dark fantasy",
        tone="grim, superstitious, wondrous",
        description=(
            "A kingdom slowly buried under a century of volcanic ash. The "
            "city of Emberhold is the last place the sun still reaches, "
            "ruled by a grieving queen and haunted by what walks the ash."
        ),
        hook=(
            "The player arrives at Emberhold's Ashgate as the evening bell "
            "rings — a stranger with reasons of their own, in a city that "
            "counts every mouth and trusts none of them."
        ),
        entries=(
            ScenarioEntry("location", "Emberhold",
                          "Last sunlit city; terraced roofs, ash-cisterns, the Queen's Spire."),
            ScenarioEntry("location", "The Ashlands",
                          "Buried country beyond the walls; ruins surface when storms strip the ash."),
            ScenarioEntry("faction", "The Bellwardens",
                          "Town watch and fire-wardens; read the ash-bells like scripture."),
            ScenarioEntry("concept", "Ashwoken",
                          "Rumored folk who breathe ash and survive the outer dark; heresy or hope."),
        ),
        cast=(
            ScenarioCast("Maren Voss", "companion",
                         "Bellwarden deserter; dry humor, owes someone a debt in every port."),
        ),
    ),
    Scenario(
        key="neon-drift",
        title="Neon Drift",
        tagline="Cyberpunk heist in a city that rents out memories.",
        world_name="Neon Drift",
        genre="cyberpunk",
        tone="sleazy, electric, darkly funny",
        description=(
            "Kettle City, where memories are a licensed commodity and the "
            "Meridian Corporation owns the license. Runners jack in, brokers "
            "flip the past, and someone has been stealing recollections "
            "straight out of sleepers."
        ),
        hook=(
            "The player wakes in a rip-out clinic with a missing week and a "
            "credstick bearing one message: 'You booked the job. Don't "
            "remember? You'll want the payment.' The clock is already running."
        ),
        entries=(
            ScenarioEntry("location", "Kettle City",
                          "Stacked megacity; rain, neon, and rent due on every breath."),
            ScenarioEntry("faction", "Meridian Corp",
                          "Memory licensing monopoly; polite lawyers, ruthless repossessors."),
            ScenarioEntry("item", "Cold decks",
                          "Offline memory rigs; untraceable, illegal, expensive."),
            ScenarioEntry("concept", "Drifters",
                          "People with swapped or missing memories; a found family of amnesiacs."),
        ),
        cast=(
            ScenarioCast("Static", "companion",
                          "Rogue netrunner in a delivery drone body; talks in radio static and sarcasm."),
        ),
    ),
    Scenario(
        key="harvest-hollow",
        title="Harvest Hollow",
        tagline="Cozy autumn mystery in a town with one too many postcards.",
        world_name="Harvest Hollow",
        genre="cozy mystery",
        tone="warm, wry, faintly uncanny",
        description=(
            "A leaf-colored town where the apple harvest is legendary and "
            "every year, one resident sends a postcard from somewhere they "
            "never actually went. This year, the postcards arrived blank."
        ),
        hook=(
            "The player steps off the 4:15 bus into Harvest Hollow at peak "
            "foliage, holding a blank postcard addressed in their own "
            "handwriting, dated tomorrow."
        ),
        entries=(
            ScenarioEntry("location", "Harvest Hollow",
                          "Maple streets, a cider mill, a library with a rumor desk."),
            ScenarioEntry("faction", "The Postcard Club",
                          "Retired folk who catalogue every blank postcard; protective of the tradition."),
            ScenarioEntry("item", "The blank postcards",
                          "Same stock, same stamp, postmarked from places that don't exist."),
            ScenarioEntry("concept", "The Long Autumn",
                          "Locals swear fall started early this year. Records disagree."),
        ),
        cast=(
            ScenarioCast("June Okafor", "companion",
                          "Library rumor-desk clerk; knows everyone's second name and half their secrets."),
        ),
    ),
)


# ---- AI-generated scenarios -------------------------------------------------------

_JSON_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "genre": {"type": "string"},
        "tone": {"type": "string"},
        "description": {"type": "string"},
        "hook": {"type": "string"},
        "entries": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "kind": {"enum": ["location", "item", "faction", "concept", "lore"]},
                    "name": {"type": "string"},
                    "summary": {"type": "string"},
                },
                "required": ["kind", "name", "summary"],
                "additionalProperties": False,
            },
            "minItems": 3,
            "maxItems": 5,
        },
        "cast": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "role": {"enum": ["npc", "companion"]},
                    "persona": {"type": "string"},
                },
                "required": ["name", "role", "persona"],
                "additionalProperties": False,
            },
            "minItems": 1,
            "maxItems": 3,
        },
    },
    "required": ["title", "genre", "tone", "description", "hook", "entries", "cast"],
    "additionalProperties": False,
}


class _GeneratedScenario(BaseModel):
    title: str
    genre: str
    tone: str
    description: str
    hook: str
    entries: list[dict[str, str]] = Field(min_length=3, max_length=5)
    cast: list[dict[str, str]] = Field(min_length=1, max_length=3)


def _system_prompt() -> str:
    return (
        "You design starting scenarios for an interactive story game. "
        "Given a short brief from the player, invent an original world: a "
        "title, genre, tone, a 2-3 sentence world description, a hook that "
        "places the player somewhere concrete at the very first moment, 3-5 "
        "seed lore entries (location/item/faction/concept/lore), and 1-3 "
        "supporting characters who could join the player. Be concrete and "
        "inviting; avoid clichés stated as facts."
    )


def generate_scenario(
    provider: Provider,
    brief: str,
    *,
    max_tokens: int = 1200,
) -> Scenario:
    """Turn a one-line brief into a Scenario. Raises ScenarioError on failure."""
    brief = brief.strip()
    if not brief:
        raise ScenarioError("describe the kind of world you want first")
    messages = [
        {"role": "system", "content": _system_prompt()},
        {"role": "user", "content": f"Player brief: {brief[:500]}"},
    ]
    last_raw = ""
    parsed: _GeneratedScenario | None = None
    for _attempt in (1, 2):
        try:
            result = provider.chat(
                messages, max_tokens=max_tokens, temperature=0.9,
                response_format={"type": "json_schema", "json_schema": {
                    "name": "scenario", "strict": True, "schema": _JSON_SCHEMA,
                }},
            )
            last_raw = result.text
            parsed = _GeneratedScenario.model_validate_json(last_raw)
            break
        except (ValueError, ValidationError) as exc:
            _log.warning("generated scenario invalid: %s", str(exc)[:200])
            messages = [
                messages[0],
                {"role": "assistant", "content": last_raw[:400]},
                {"role": "user", "content": "Invalid. Reply with schema-valid JSON only."},
            ]
        except AIError as exc:
            raise ScenarioError(f"model call failed: {exc}") from exc
    if parsed is None:
        raise ScenarioError("the model could not produce a valid scenario")

    def clip(text: str, limit: int) -> str:
        return " ".join(str(text).split())[:limit]

    return Scenario(
        key="generated",
        title=clip(parsed.title, 60),
        tagline=clip(f"{parsed.genre} — {parsed.tone}", 120),
        world_name=clip(parsed.title, 80),
        genre=clip(parsed.genre, 60),
        tone=clip(parsed.tone, 80),
        description=clip(parsed.description, 1200),
        hook=clip(parsed.hook, 600),
        entries=tuple(
            ScenarioEntry(kind=e["kind"], name=clip(e["name"], 80),
                          summary=clip(e["summary"], 600))
            for e in parsed.entries
        ),
        cast=tuple(
            ScenarioCast(name=clip(c["name"], 60), role=c["role"],
                         persona=clip(c["persona"], 300))
            for c in parsed.cast
        ),
        generated=True,
    )


class ScenarioError(RuntimeError):
    pass

"""Configured world generation: player picks the bones, the AI fills the lore.

Same discipline as scenario generation: strict json_schema first, tolerant
JSON extraction on retry, and every explicit choice in the config is a
REQUIREMENT the prompt states as such. Unspecified fields are the model's
to decide — but they must not contradict the fields the player did set.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, Field, ValidationError

from ..ai.provider import AIError, Provider
from ..logging_setup import get_logger
from .scenario import parse_json_reply

_log = get_logger("engines.worldgen")

TECH_LEVELS = ("Primitive", "Medieval", "Industrial", "Contemporary",
               "Advanced", "Futuristic", "Mixed")
MAGIC_SYSTEMS = ("None", "Forbidden", "Rare", "Regulated", "Common",
                 "Unrestricted")
CIVILIZATIONS = ("Tribal", "Feudal", "Kingdoms", "Empires", "Republics",
                 "Modern nations", "Galactic civilizations")
SOCIETIES = ("Egalitarian", "Hierarchical", "Authoritarian", "Theocratic",
             "Lawless", "Fragmented")
DENSITIES = ("Isolated", "Rural", "Small settlements", "Urban",
             "Densely populated")
GEOGRAPHIES = ("Single region", "Multiple continents", "Archipelago",
               "Undiscovered spot", "Underground world", "Floating islands",
               "Multiple planets", "Multiple dimensions")
FACTION_LEVELS = ("None", "Few", "Several competing factions", "Many")
THREAT_LEVELS = ("Peaceful", "Low", "Moderate", "Dangerous", "Extreme",
                 "Constant danger")
CREATURE_LEVELS = ("None", "Wildlife only", "Monsters",
                   "Intelligent species", "Mythical creatures")
RELIGIONS = ("None", "Monotheistic", "Polytheistic", "Multiple religions",
             "Supernatural gods are real")
ANOMALIES = ("None", "Rare anomalies", "Frequent anomalies",
             "Reality is unstable")
HISTORIES = ("Ancient civilization", "Recent war", "Lost empire",
             "Technological revolution", "Unknown history")

CREATURE_GROUPS = ("Wild Animals", "Domesticated Animals", "Monsters",
                   "Mythical creatures")

# Ready-made rosters so a player can say "fantasy" in one click;
# "Custom" in the UI opens the full checkbox grid.
RACE_PRESETS: dict[str, tuple[str, ...]] = {
    "Classic Fantasy": ("Elves", "Dwarves", "Orcs", "Halflings", "Gnomes",
                        "Goblins", "Trolls", "Ogres", "Giants", "Dragonkin",
                        "Wild Animals", "Domesticated Animals"),
    "High Fantasy": ("Elves", "Dwarves", "Halflings", "Gnomes", "Dragons",
                     "Phoenix folk", "Elementals", "Treants", "Fairies",
                     "Centaurs", "Merfolk", "Wild Animals"),
    "Dark Fantasy": ("Vampires", "Werewolves", "Ghouls", "Ghosts", "Wights",
                     "Liches", "Dhampirs", "Demons", "Goblins", "Orcs",
                     "Wild Animals"),
    "Horror": ("Vampires", "Werewolves", "Ghouls", "Ghosts", "Deep Ones",
               "Skinwalkers", "Insectfolk", "Wild Animals"),
    "Urban Fantasy": ("Vampires", "Werewolves", "Fairies", "Selkies",
                      "Kitsune", "Dhampirs", "Ghosts", "Golem-folk",
                      "Wild Animals", "Domesticated Animals"),
    "Science Fiction": ("Androids", "Cyborgs", "Mutants",
                        "Artificial intelligences", "Alien races",
                        "Genetic chimeras", "Hive minds",
                        "Uplifted Animals"),
    "Post-Apocalyptic": ("Mutants", "Ghouls", "Ghosts", "Cyborgs",
                         "Insectfolk", "Uplifted Animals", "Wild Animals"),
    "Mythic & Divine": ("Angels", "Demons", "Tieflings", "Aasimar",
                        "Nephilim", "Primordial beings", "Divine spirits",
                        "Elementals"),
    "Beast & Fae only": ("Beastfolk", "Ratkin", "Birdfolk", "Insectfolk",
                         "Foxfolk", "Mushroomfolk", "Fairies", "Pixies",
                         "Selkies", "Kitsune", "Wild Animals"),
    "Humans only": ("Domesticated Animals", "Wild Animals"),
}

# One flat roster, grouped only so browsing feels sane — the UI shows
# every entry as a plain checkbox (no tiers), so a horror, a space opera
# and a sword-and-sorcery world can all find their peoples.
RACES: tuple[str, ...] = (
    # classic fantasy
    "Elves", "Dwarves", "Orcs", "Halflings", "Gnomes", "Goblins",
    "Half-Elves", "Half-Orcs", "Trolls", "Ogres", "Giants", "Kobolds",
    "Lizardfolk", "Treants", "Golem-folk",
    # fae & folklore
    "Fairies", "Pixies", "Selkies", "Kitsune", "Huldra", "Satyrs",
    "Dryads", "Nymphs", "Centaurs", "Harpies", "Minotaurs", "Naga",
    "Sphinx-folk",
    # beast & tribal
    "Beastfolk", "Ratkin", "Birdfolk", "Insectfolk", "Arachnids",
    "Mushroomfolk", "Sharkkin", "Foxfolk", "Uplifted Animals",
    # aquatic
    "Merfolk", "Tritons", "Sirens", "Deep Ones",
    # undead & horror
    "Vampires", "Werewolves", "Ghouls", "Ghosts", "Wights", "Liches",
    "Revenants", "Dhampirs", "Skinwalkers",
    # divine & infernal
    "Angels", "Demons", "Tieflings", "Aasimar", "Cambions", "Nephilim",
    "Elementals", "Primordial beings", "Divine spirits",
    # draconic & mythical
    "Dragonkin", "Dragonborn", "Dragons", "Phoenix folk",
    # science fiction
    "Androids", "Cyborgs", "Mutants", "Artificial intelligences",
    "Alien races", "Genetic chimeras", "Hive minds",
)


@dataclass(frozen=True)
class CustomRace:
    name: str
    description: str = ""


@dataclass(frozen=True)
class WorldConfig:
    """Explicit world choices; None/"" means the model decides."""
    tech_level: str | None = None
    magic_system: str | None = None
    civilization: str | None = None
    society: str | None = None
    population_density: str | None = None
    geography: str | None = None
    factions: str | None = None
    threat_level: str | None = None
    creatures: str | None = None
    religion: str | None = None
    anomalies: str | None = None
    history: str | None = None
    brief: str | None = None
    races: tuple[str, ...] = ()
    custom_races: tuple[CustomRace, ...] = ()

    def brief_lines(self) -> list[str]:
        labels = [
            ("tech_level", "Technology level"),
            ("magic_system", "Magic system"),
            ("civilization", "Civilization"),
            ("society", "Society"),
            ("population_density", "Population density"),
            ("geography", "Geography"),
            ("factions", "Factions"),
            ("threat_level", "Threat level"),
            ("creatures", "Non-human creatures"),
            ("religion", "Religion"),
            ("anomalies", "World anomalies"),
            ("history", "Historical background"),
            ("brief", "Player notes"),
        ]
        lines = []
        for attr, label in labels:
            value = getattr(self, attr)
            if value:
                lines.append(f"{label}: {value}")
        races = list(self.races)
        if self.creatures and self.creatures not in races:
            races.append(self.creatures)
        if races:
            lines.append("Races & creatures that exist (weave them into "
                         "society, factions and history; invent fitting "
                         "detail for group entries): "
                         + ", ".join(races))
        for race in self.custom_races:
            lines.append(f"Custom race {race.name}: "
                         f"{race.description or 'invent fitting details'}")
        return lines


class _GeneratedWorld(BaseModel):
    name: str
    genre: str
    tone: str
    description: str
    entries: list[dict[str, str]] = Field(min_length=5, max_length=10)


_WORLD_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "name": {"type": "string"},
        "genre": {"type": "string"},
        "tone": {"type": "string"},
        "description": {"type": "string"},
        "entries": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "kind": {"enum": ["location", "item", "faction",
                                      "concept", "lore"]},
                    "name": {"type": "string"},
                    "summary": {"type": "string"},
                    "details": {"type": "string"},
                },
                "required": ["kind", "name", "summary", "details"],
                "additionalProperties": False,
            },
            "minItems": 5,
            "maxItems": 10,
        },
    },
    "required": ["name", "genre", "tone", "description", "entries"],
    "additionalProperties": False,
}


def _system_prompt() -> str:
    return (
        "You design complete settings for an interactive story game. The "
        "player gives explicit choices; treat every stated choice as a hard "
        "requirement and fill ONLY the unspecified parts with ideas that fit "
        "them. Never contradict a stated choice. If races are listed, give "
        "each one a real place in the world's societies, factions or "
        "history. Return a world name, genre, tone, a 2-4 sentence "
        "description, and 5-10 seed lore entries (kind: location/item/"
        "faction/concept/lore) with a one-line summary and a short "
        "details paragraph each."
    )


@dataclass
class GeneratedWorld:
    name: str
    genre: str
    tone: str
    description: str
    entries: list[dict[str, str]] = field(default_factory=list)


def generate_world(
    provider: Provider,
    config: WorldConfig,
    *,
    max_tokens: int = 5000,
) -> GeneratedWorld:
    lines = config.brief_lines()
    user = ("\\n".join(lines) if lines else
            "Surprise the player with an original world.")
    messages = [
        {"role": "system", "content": _system_prompt()},
        {"role": "user", "content":
         "Explicit player choices — REQUIREMENTS, honor every one:\n" + user},
    ]
    parsed: _GeneratedWorld | None = None
    last_error = ""
    for attempt in (1, 2):
        try:
            kwargs: dict[str, Any] = {}
            if attempt == 1:
                kwargs["response_format"] = {
                    "type": "json_schema", "json_schema": {
                        "name": "world", "strict": True,
                        "schema": _WORLD_SCHEMA,
                    },
                }
            else:
                messages = [
                    messages[0],
                    {"role": "user", "content": messages[1]["content"] +
                     "\n\nReply with ONLY one JSON object shaped like "
                     '{"name, genre, tone, description, '
                     'entries:[{kind,name,summary,details}]}'},
                ]
            result = provider.chat(messages, max_tokens=max_tokens,
                                   temperature=0.9, **kwargs)
            raw = result.text.strip()
            if not raw:
                raise ValueError("model returned an empty completion")
            parsed = _GeneratedWorld.model_validate_json(parse_json_reply(raw))
            break
        except (ValueError, ValidationError) as exc:
            last_error = str(exc)[:200]
            _log.warning("generated world invalid (attempt %d): %s",
                         attempt, last_error)
        except AIError as exc:
            raise WorldGenError(f"model call failed: {exc}") from exc
    if parsed is None:
        raise WorldGenError(
            f"the model could not produce a valid world (last error: {last_error})")

    def clip(text: str, limit: int) -> str:
        return " ".join(str(text).split())[:limit]

    return GeneratedWorld(
        name=clip(parsed.name, 80),
        genre=clip(parsed.genre, 60),
        tone=clip(parsed.tone, 80),
        description=clip(parsed.description, 1500),
        entries=[
            {"kind": e.get("kind", "lore"), "name": clip(e.get("name", "?"), 80),
             "summary": clip(e.get("summary", ""), 300),
             "details": clip(e.get("details", ""), 1200)}
            for e in parsed.entries if e.get("name")
        ],
    )


class WorldGenError(RuntimeError):
    pass

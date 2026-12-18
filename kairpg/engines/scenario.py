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
    portrait: str = ""  # base64 PNG, from a character card import
    extra_fields: dict[str, str] = field(default_factory=dict)  # sheet fields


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
    # lenient: a local model sometimes omits cast on the schema-less retry;
    # a cast-less scenario is still valid (the editor can add cast later)
    cast: list[dict[str, str]] = Field(default_factory=list, max_length=3)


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


def extract_json(text: str) -> str:
    """Pull the first JSON object out of a reply (fences, chatter, trailing
    prose). Raises ValueError when there is none."""
    start = text.find("{")
    if start < 0:
        raise ValueError("no JSON object in reply")
    depth = 0
    in_string = False
    escape = False
    for i in range(start, len(text)):
        ch = text[i]
        if in_string:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[start:i + 1]
    raise ValueError("unbalanced JSON object in reply")


def salvage_json(text: str) -> str:
    """Close a JSON object that the model ran out of tokens mid-way:
    terminate an open string, drop a dangling partial value, close all
    open brackets, remove trailing commas."""
    start = text.find("{")
    if start < 0:
        raise ValueError("no JSON object to salvage")
    body = text[start:]
    out = []
    stack: list[str] = []
    in_string = False
    escape = False
    for ch in body:
        if in_string:
            out.append(ch)
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
            out.append(ch)
        elif ch in "{[":
            stack.append("}" if ch == "{" else "]")
            out.append(ch)
        elif ch in "}]":
            if stack and stack[-1] == ch:
                stack.pop()
            out.append(ch)
        else:
            out.append(ch)
    repaired = "".join(out)
    if in_string:
        repaired += '"'
    # drop a dangling key or partial value: ",\s*"[^"]*"\s*:?\s*$" or trailing token
    import re as _re
    repaired = _re.sub(r',\s*"[^"]*"\s*:?\s*$', "", repaired)
    repaired = _re.sub(r",\s*$", "", repaired)
    repaired += "".join(reversed(stack))
    return repaired


def parse_json_reply(text: str) -> str:
    """Tolerant parse: whole object first, salvage second."""
    try:
        return extract_json(text)
    except ValueError:
        return salvage_json(text)


def _user_content(brief: str, config: ScenarioConfig | None) -> str:
    parts = []
    if brief:
        parts.append(f"Player brief: {brief[:500]}")
    if config is not None:
        lines = config.brief_lines()
        if lines:
            parts.append(
                "Explicit player choices — these are REQUIREMENTS, every "
                "one must be visibly honored:\n" + "\n".join(lines))
        if config.world_name:
            parts.append(
                "Precedence: this is set inside an existing world — its "
                "own era, technology and rules outrank any conflicting "
                "choice; adapt the scenario to the world, never the "
                "other way round.")
    if not parts:
        parts.append("Surprise the player with an original setting.")
    return "\n\n".join(parts)


def generate_scenario(
    provider: Provider,
    brief: str = "",
    *,
    config: ScenarioConfig | None = None,
    max_tokens: int = 4000,
) -> Scenario:
    """Turn a brief and/or a ScenarioConfig into a Scenario.

    First attempt uses strict json_schema; local models sometimes return an
    empty completion under schema constraints (their output budget goes to
    reasoning), so the retry drops response_format and extracts the JSON
    object tolerantly. Raises ScenarioError on failure.
    """
    messages = [
        {"role": "system", "content": _system_prompt()},
        {"role": "user", "content": _user_content(brief.strip(), config)},
    ]
    parsed: _GeneratedScenario | None = None
    last_error = ""
    for attempt in (1, 2):
        try:
            kwargs: dict[str, Any] = {}
            if attempt == 1:
                kwargs["response_format"] = {
                    "type": "json_schema", "json_schema": {
                        "name": "scenario", "strict": True,
                        "schema": _JSON_SCHEMA,
                    },
                }
            else:
                messages = [
                    messages[0],
                    {"role": "user", "content": messages[1]["content"] +
                     "\n\nReply with ONLY one JSON object shaped like "
                     '{"title, genre, tone, description, hook, '
                     "entries:[{kind,name,summary}], "
                     'cast:[{name,role,persona}]}'},
                ]
            result = provider.chat(
                messages, max_tokens=max_tokens, temperature=0.9, **kwargs)
            raw = result.text.strip()
            if not raw:
                raise ValueError("model returned an empty completion "
                                 "(raise [story] max_output_tokens?)")
            parsed = _GeneratedScenario.model_validate_json(parse_json_reply(raw))
            break
        except (ValueError, ValidationError) as exc:
            last_error = str(exc)[:200]
            _log.warning("generated scenario invalid (attempt %d): %s",
                         attempt, last_error)
        except AIError as exc:
            raise ScenarioError(f"model call failed: {exc}") from exc
    if parsed is None:
        raise ScenarioError(
            "the model could not produce a valid scenario "
            f"(last error: {last_error})")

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
            ScenarioCast(name=clip(c["name"], 60), role=c.get("role", ""),
                         persona=clip(c.get("persona", ""), 300))
            for c in parsed.cast
        ),
        generated=True,
    )


class ScenarioError(RuntimeError):
    pass


# ---- configured generation ----------------------------------------------------

GENRES = ("Fantasy", "Sci-fi", "Modern", "Horror", "Mystery", "Romance",
          "Adventure", "Historical", "Post-apocalyptic")
TONES = ("Dark", "Serious", "Lighthearted", "Humorous", "Dramatic",
         "Realistic", "Atmospheric")
STARTING_SITUATIONS = ("Ordinary day", "Unexpected encounter", "Emergency",
                       "Arrival", "Journey", "Imprisonment", "Ongoing conflict")
MAIN_CONFLICTS = ("Personal", "Political", "Supernatural", "Social",
                  "Survival", "Mystery")
TIME_PERIODS = ("Ancient", "Medieval", "Modern", "Futuristic")
SUPERNATURAL_LEVELS = ("None", "Rare", "Common", "Dominant")
OPENING_CONTEXTS = ("Start immediately in the action", "Introductory scene",
                    "Gradual introduction")
PLAYER_ROLES = ("Ordinary person", "Hero", "Villain", "Adventurer",
                "Detective", "Leader", "Outcast", "Survivor")
PLAYER_ORIGINS = ("Native to the world",
                  "Reincarnated in a different life after dying",
                  "Reincarnated from Another World")
STORY_SCALES = ("Personal", "Local", "Regional", "National",
                "World-changing", "Cosmic")
STARTING_RESOURCES = ("Wealthy", "Comfortable", "Limited", "Poor", "Destitute")
KNOWLEDGE_LEVELS = ("Unaware of the world", "Basic knowledge", "Experienced",
                    "Expert")

PREMISE_POOL = (
    "a debt from a past life comes collecting",
    "an old promise becomes a new road",
    "the wrong message reaches the right person",
    "a safe place stops being safe",
    "a stranger offers exactly what was just lost",
    "an honest mistake in a dishonest town",
    "the last honest job in a rotten business",
    "a door that was bricked shut is open",
)


@dataclass(frozen=True)
class ScenarioConfig:
    """Explicit player choices; None/"" means the model decides.

    The generator treats every set field as a REQUIREMENT — the whole point
    of the dialog is that what the player picked is what they get.
    """
    genre: str | None = None
    tone: str | None = None
    premise: str | None = None          # user-defined premise line
    world_name: str | None = None       # set inside an existing saved world
    world_summary: str | None = None
    starting_situation: str | None = None
    main_conflict: str | None = None
    time_period: str | None = None
    supernatural: str | None = None
    opening_context: str | None = None
    player_role: str | None = None
    player_origin: str | None = None
    story_scale: str | None = None
    starting_resources: str | None = None
    knowledge_level: str | None = None

    def brief_lines(self) -> list[str]:
        labels = [
            ("genre", "Genre"), ("tone", "Tone"),
            ("starting_situation", "Starting situation"),
            ("main_conflict", "Main conflict"),
            ("time_period", "Time period"),
            ("supernatural", "Supernatural elements"),
            ("opening_context", "Opening context"),
            ("player_role", "Player role"),
            ("player_origin", "Player origin"),
            ("story_scale", "Story scale"),
            ("starting_resources", "Starting resources"),
            ("knowledge_level", "Knowledge level"),
        ]
        lines = []
        for attr, label in labels:
            value = getattr(self, attr)
            if value:
                lines.append(f"{label}: {value}")
        if self.premise:
            lines.append(f"Premise (honor it): {self.premise}")
        if self.world_name:
            summary = f" — {self.world_summary}" if self.world_summary else ""
            lines.append(f"Set inside the established world: "
                         f"{self.world_name}{summary}")
        return lines


# ---- library serialization ------------------------------------------------------

import json as _json
from dataclasses import asdict as _asdict


def scenario_to_json(scenario: Scenario) -> str:
    return _json.dumps(_asdict(scenario), ensure_ascii=False)


def scenario_from_json(raw: str) -> Scenario | None:
    """Rebuild a saved Scenario; None when unusable (schema drift)."""
    if not raw:
        return None
    try:
        data = _json.loads(raw)
        return Scenario(
            key=str(data.get("key", "saved")),
            title=str(data["title"]),
            tagline=str(data.get("tagline", "")),
            world_name=str(data.get("world_name", "")),
            genre=str(data.get("genre", "")),
            tone=str(data.get("tone", "")),
            description=str(data.get("description", "")),
            hook=str(data.get("hook", "")),
            entries=tuple(ScenarioEntry(**e) for e in data.get("entries", [])),
            cast=tuple(ScenarioCast(**c) for c in data.get("cast", [])),
            generated=bool(data.get("generated", True)),
        )
    except (ValueError, KeyError, TypeError):
        _log.warning("discarding unreadable saved scenario json")
        return None


def scenario_config_to_json(config: ScenarioConfig) -> str:
    return _json.dumps(_asdict(config), ensure_ascii=False)


def scenario_config_from_json(raw: str) -> ScenarioConfig:
    try:
        data = _json.loads(raw)
    except ValueError:
        return ScenarioConfig()
    known = {f for f in ScenarioConfig.__dataclass_fields__}
    return ScenarioConfig(**{k: v for k, v in data.items() if k in known})

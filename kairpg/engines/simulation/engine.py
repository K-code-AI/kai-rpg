"""Simulation engine: story clock math and tick prompt/parsing.

Pure domain logic — no Qt, no HTTP, no SQLite. The AI's role is exactly one
thing: propose 0-3 short off-screen world events per tick, under a strict
json_schema. Everything else (clock advancement, validation, budgets) is
Python. Approved events become ordinary memories through the services.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from pydantic import BaseModel, Field, ValidationError

STORY_TIME_FORMAT = "%Y-%m-%dT%H:%M"
MAX_EVENTS_PER_TICK = 3
MAX_EVENT_CHARS = 240

_TICK_SYSTEM = (
    "You advance a roleplaying world's clock by a number of in-world minutes. "
    "Propose 0 to 3 brief events that could plausibly happen OFF-SCREEN in "
    "that span: weather, factions moving, news arriving, NPCs pursuing their "
    "own plans. Never act for the player character, never change stats or "
    "invent magic rules that contradict the world lore. Each event is one "
    "sentence, at most 240 characters. importance 1 (color) to 5 (plot). "
    "An empty list is a perfectly good answer — do not force events. JSON only."
)

TICK_SCHEMA = {
    "type": "object",
    "properties": {
        "events": {
            "type": "array",
            "maxItems": MAX_EVENTS_PER_TICK,
            "items": {
                "type": "object",
                "properties": {
                    "text": {"type": "string"},
                    "importance": {"type": "integer"},
                },
                "required": ["text", "importance"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["events"],
    "additionalProperties": False,
}


class SimulationError(RuntimeError):
    pass


class EventDraft(BaseModel):
    text: str = Field(min_length=1, max_length=MAX_EVENT_CHARS)
    importance: int = Field(ge=1, le=5)


class EventList(BaseModel):
    events: list[EventDraft] = Field(default_factory=list)


def parse_story_time(value: str) -> datetime:
    try:
        return datetime.strptime(value, STORY_TIME_FORMAT)
    except ValueError as exc:
        raise SimulationError(
            f"story time must look like 2026-01-01T08:00, got {value!r}"
        ) from exc


def format_story_time(moment: datetime) -> str:
    return moment.strftime(STORY_TIME_FORMAT)


def advance_story_time(value: str, minutes: int) -> str:
    if minutes < 1:
        raise SimulationError("tick_minutes must be positive")
    return format_story_time(parse_story_time(value) + timedelta(minutes=minutes))


def utc_now_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def is_due(clock: dict, now_real: datetime) -> bool:
    """Pure due-check: enabled, and the real interval since last_tick_at elapsed.

    A clock that never ticked (last_tick_at NULL) is due immediately once
    enabled. A corrupt stamp is treated as never-ticked rather than stuck.
    """
    if not clock["enabled"]:
        return False
    if clock["last_tick_at"] is None:
        return True
    try:
        last = datetime.strptime(clock["last_tick_at"], "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=timezone.utc
        )
    except ValueError:
        return True
    return (now_real - last) >= timedelta(seconds=int(clock["tick_interval_seconds"]))


def build_tick_messages(
    *,
    campaign_name: str,
    world_block: str,
    cast_names: list[str],
    story_time: str,
    minutes: int,
    recent_events: list[str],
    recent_story: str,
) -> list[dict]:
    parts = [
        f"Campaign: {campaign_name}",
        f"Current in-world time: {story_time}. Advance it by {minutes} minutes.",
        f"Cast the player travels with: {', '.join(cast_names) or '(none)'}",
    ]
    if world_block:
        parts.append(world_block)
    if recent_events:
        parts.append("Events from recent ticks (do not repeat):\n"
                     + "\n".join(f"- {e}" for e in recent_events))
    if recent_story:
        parts.append("Where the story left off:\n" + recent_story)
    parts.append("Propose the off-screen events for this span as JSON.")
    return [
        {"role": "system", "content": _TICK_SYSTEM},
        {"role": "user", "content": "\n\n".join(parts)},
    ]


def parse_events(text: str) -> list[EventDraft]:
    raw = text.strip()
    if not raw.startswith("{"):
        start, end = raw.find("{"), raw.rfind("}")
        if start == -1 or end <= start:
            raise ValueError("no JSON object in reply")
        raw = raw[start : end + 1]
    drafts = EventList.model_validate_json(raw).events
    return [d for d in drafts if d.text.strip()][:MAX_EVENTS_PER_TICK]

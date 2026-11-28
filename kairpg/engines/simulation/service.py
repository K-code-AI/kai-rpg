"""Simulation services: clock control, tick execution, review queue.

`SimulationService` owns clock configuration and the human decisions
(approve -> an ordinary accepted memory with source 'simulation'; reject ->
audit trail). `TickRunner` performs one tick: build the prompt from world/
cast/story context, call the model under the strict tick schema, retry once,
and store ONLY pending rows; the clock advances only on a successful tick.
"""
from __future__ import annotations

from datetime import datetime

from ...ai.provider import AIError, Provider
from ...core.campaigns import CampaignService
from ...engines.memory.service import MemoryService
from ...logging_setup import get_logger
from ...storage.repositories import SimRepository
from .engine import (
    TICK_SCHEMA,
    EventDraft,
    SimulationError,
    advance_story_time,
    build_tick_messages,
    format_story_time,
    parse_events,
    parse_story_time,
    utc_now_stamp,
)

_log = get_logger("engines.simulation")


class SimConfigError(SimulationError):
    pass


class EventNotFound(SimulationError):
    pass


class SimulationService:
    def __init__(self, sim_repo: SimRepository, memories: MemoryService,
                 campaigns: CampaignService):
        self._sim = sim_repo
        self._memories = memories
        self._campaigns = campaigns

    def campaign_name(self, campaign_id: int) -> str:
        return self._campaigns.get(campaign_id).name

    def get_clock_if_exists(self, campaign_id: int) -> dict | None:
        """Lookup without creating — the UI timer must not seed clocks."""
        return self._sim.get_clock(campaign_id)

    def clock(self, campaign_id: int) -> dict:
        clock = self._sim.get_clock(campaign_id)
        if clock is None:
            start = format_story_time(datetime.now().replace(second=0, microsecond=0))
            clock = self._sim.upsert_clock(
                campaign_id, story_time=start, tick_minutes=60,
                tick_interval_seconds=300, enabled=0,
            )
        return clock

    def configure(self, campaign_id: int, *, story_time: str | None = None,
                  tick_minutes: int | None = None,
                  tick_interval_seconds: int | None = None,
                  enabled: bool | None = None) -> dict:
        clock = self.clock(campaign_id)
        if tick_minutes is not None and not 1 <= int(tick_minutes) <= 1440:
            raise SimConfigError("tick_minutes must be between 1 and 1440")
        if tick_interval_seconds is not None and int(tick_interval_seconds) < 30:
            raise SimConfigError("tick interval must be at least 30 real seconds")
        if story_time is not None:
            parse_story_time(story_time)  # raises SimulationError on bad format
        return self._sim.upsert_clock(
            campaign_id,
            story_time=story_time if story_time is not None else clock["story_time"],
            tick_minutes=(int(tick_minutes) if tick_minutes is not None
                          else int(clock["tick_minutes"])),
            tick_interval_seconds=(int(tick_interval_seconds)
                                   if tick_interval_seconds is not None
                                   else int(clock["tick_interval_seconds"])),
            enabled=(int(bool(enabled)) if enabled is not None else int(clock["enabled"])),
        )

    def pending(self, campaign_id: int) -> list[dict]:
        return self._sim.list_events(campaign_id, "pending")

    def history(self, campaign_id: int, limit: int = 20) -> list[dict]:
        return self._sim.list_events(campaign_id, limit=limit)

    def approve(self, event_id: int) -> int:
        """Turn a pending event into canon memory; returns the memory id."""
        event = self._sim.get_event(event_id)
        if event is None:
            raise EventNotFound(f"sim event {event_id} does not exist")
        if event["status"] != "pending":
            raise SimulationError("that event is not pending")
        memory = self._memories.add(
            int(event["campaign_id"]), event["text"],
            kind="event", importance=int(event["importance"]),
            source="simulation",
        )
        if not self._sim.resolve_event(event_id, "applied", memory.id):
            raise SimulationError("that event is not pending")
        _log.info("approved sim event #%d as memory #%d", event_id, memory.id)
        return memory.id

    def reject(self, event_id: int) -> None:
        if not self._sim.resolve_event(event_id, "rejected"):
            raise SimulationError("that event is not pending")


class TickRunner:
    """One tick, executed off the UI thread by whoever schedules it."""

    def __init__(self, provider: Provider, sims: SimulationService,
                 sim_repo: SimRepository, *,
                 world_provider=None,   # Callable[[cid, text], str]
                 cast_names=None,       # Callable[[cid], list[str]]
                 conversations=None):   # ConversationService
        self._provider = provider
        self._sims = sims
        self._sim = sim_repo
        self._world_provider = world_provider
        self._cast_names = cast_names
        self._conversations = conversations

    def tick(self, campaign_id: int, *, max_tokens: int = 500) -> list[dict]:
        clock = self._sims.clock(campaign_id)
        next_story = advance_story_time(clock["story_time"], int(clock["tick_minutes"]))

        world_block = self._world_provider(campaign_id, "") if self._world_provider else ""
        cast = self._cast_names(campaign_id) if self._cast_names else []
        recent_events = [e["text"] for e in self._sim.list_events(campaign_id, limit=8)]

        messages = build_tick_messages(
            campaign_name=self._sims.campaign_name(campaign_id),
            world_block=world_block, cast_names=cast,
            story_time=clock["story_time"], minutes=int(clock["tick_minutes"]),
            recent_events=recent_events, recent_story=self._recent_story(campaign_id),
        )

        drafts: list[EventDraft] | None = None
        last_error = "unknown"
        last_raw = ""
        for _attempt in (1, 2):
            try:
                result = self._provider.chat(
                    messages, max_tokens=max_tokens, temperature=0.7,
                    response_format={"type": "json_schema", "json_schema": {
                        "name": "world_events", "strict": True, "schema": TICK_SCHEMA,
                    }},
                )
                last_raw = result.text
                drafts = parse_events(result.text)
                break
            except ValueError as exc:
                last_error = str(exc)[:250]
                _log.warning("tick reply invalid: %s", last_error)
                messages = messages[:2] + [
                    {"role": "assistant", "content": last_raw[:400]},
                    {"role": "user", "content": "Invalid. Reply with schema-valid JSON only."},
                ]
            except AIError as exc:
                raise SimulationError(f"model call failed: {exc}") from exc
        if drafts is None:
            raise SimulationError(f"model returned invalid JSON twice: {last_error}")

        tick_no = int(clock["tick_count"]) + 1
        stored = [self._sim.add_event(campaign_id, tick_no,
                                      draft.text.strip(), draft.importance)
                  for draft in drafts]
        # the clock advances only after a fully successful tick
        self._sim.advance_clock(campaign_id, story_time=next_story,
                                last_tick_at=utc_now_stamp())
        _log.info("tick #%d for campaign %d: %d proposed event(s)",
                  tick_no, campaign_id, len(stored))
        return stored

    def _recent_story(self, campaign_id: int) -> str:
        if self._conversations is None:
            return ""
        conversation = self._conversations.ensure_for_campaign(campaign_id)
        history = self._conversations.history(conversation.id)[-2:]
        return "\n".join(
            f"{'Player' if m['role'] == 'user' else 'Narrator'}: {m['content'][:300]}"
            for m in history
        )

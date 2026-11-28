"""Simulation engine: clock math, due-check, tick parsing — all pure."""
import json
from datetime import datetime, timedelta, timezone

import pytest

from kairpg.engines.simulation.engine import (
    MAX_EVENT_CHARS,
    MAX_EVENTS_PER_TICK,
    SimulationError,
    advance_story_time,
    build_tick_messages,
    format_story_time,
    is_due,
    parse_events,
    parse_story_time,
)


# ---- story-time math -----------------------------------------------------------

def test_parse_and_format_roundtrip():
    moment = parse_story_time("2026-01-31T23:59")
    assert format_story_time(moment) == "2026-01-31T23:59"


@pytest.mark.parametrize("bad", ["", "2026-01-01", "2026-13-01T00:00",
                                 "2026-01-01 08:00", "yesterday"])
def test_parse_rejects(bad):
    with pytest.raises(SimulationError):
        parse_story_time(bad)


def test_advance_across_days_and_year():
    assert advance_story_time("2026-01-31T23:30", 60) == "2026-02-01T00:30"
    assert advance_story_time("2026-12-31T23:00", 120) == "2027-01-01T01:00"
    assert advance_story_time("2026-01-01T00:00", 1440) == "2026-01-02T00:00"


def test_advance_rejects_bad_inputs():
    with pytest.raises(SimulationError):
        advance_story_time("2026-01-01T00:00", 0)
    with pytest.raises(SimulationError):
        advance_story_time("nope", 5)


# ---- due-check -------------------------------------------------------------------

def _clock(**over):
    base = {"enabled": 1, "last_tick_at": None, "tick_interval_seconds": 300}
    base.update(over)
    return base


NOW = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)


def test_due_rules():
    assert not is_due(_clock(enabled=0), NOW)
    assert is_due(_clock(), NOW)                     # never ticked -> due
    assert is_due(_clock(last_tick_at="2026-01-01T11:55:00Z"), NOW)   # exactly 300s
    assert not is_due(_clock(last_tick_at="2026-01-01T11:55:01Z"), NOW)
    assert is_due(_clock(last_tick_at="garbage"), NOW)  # corrupt -> due


# ---- event parsing -----------------------------------------------------------------

def _payload(*events):
    return json.dumps({"events": list(events)})


def test_parse_valid_events():
    drafts = parse_events(_payload(
        {"text": "Rain begins over the harbour.", "importance": 2},
        {"text": "A rider arrives from the mill.", "importance": 4},
    ))
    assert len(drafts) == 2 and drafts[1].importance == 4


def test_parse_fenced_and_wrapped():
    inner = _payload({"text": "Bell tolls.", "importance": 1})
    assert parse_events(f"```json\n{inner}\n```")
    assert parse_events(f"Sure! {inner} Hope that helps.")


def test_parse_drops_blank_and_caps_count():
    drafts = parse_events(_payload(
        *[{"text": f"event {i}", "importance": 2} for i in range(10)],
        {"text": "   ", "importance": 3},
    ))
    assert len(drafts) == MAX_EVENTS_PER_TICK


def test_parse_rejects_bad_importance_and_missing_fields():
    with pytest.raises(Exception):
        parse_events(_payload({"text": "x", "importance": 9}))
    with pytest.raises(Exception):
        parse_events(_payload({"text": "x"}))
    with pytest.raises(ValueError):
        parse_events("no json here")


def test_event_length_bound():
    with pytest.raises(Exception):
        parse_events(_payload({"text": "x" * (MAX_EVENT_CHARS + 1), "importance": 1}))


# ---- prompt assembly ------------------------------------------------------------------

def test_tick_messages_content():
    messages = build_tick_messages(
        campaign_name="Nightfall", world_block="WORLD — Ashford",
        cast_names=["Vex"], story_time="2026-01-01T08:00", minutes=60,
        recent_events=["Fog rolls in."], recent_story="Player: open the door",
    )
    assert messages[0]["role"] == "system"
    user = messages[1]["content"]
    for needle in ("Nightfall", "2026-01-01T08:00", "60 minutes", "Vex",
                   "WORLD — Ashford", "Fog rolls in.", "open the door"):
        assert needle in user

"""Simulation services + TurnSlot: clock control, tick flow, review queue."""
import json
import threading
import time
from datetime import datetime, timezone

import pytest

from kairpg.ai.provider import MockProvider
from kairpg.engines.memory.service import MemoryService
from kairpg.engines.simulation.scheduler import TurnSlot
from kairpg.engines.simulation.service import (
    EventNotFound,
    SimConfigError,
    SimulationError,
    SimulationService,
    TickRunner,
)
from kairpg.storage.repositories import (
    MemoryRepository,
    SimRepository,
)


@pytest.fixture()
def cid(service) -> int:
    return service.create("Nightfall").id


@pytest.fixture()
def sims(db_conn, service) -> SimulationService:
    return SimulationService(
        SimRepository(db_conn), MemoryService(MemoryRepository(db_conn)), service
    )


@pytest.fixture()
def sim_repo(db_conn) -> SimRepository:
    return SimRepository(db_conn)


def _reply(*events):
    return json.dumps({"events": list(events)})


def runner_for(sims, sim_repo, provider, service):
    return TickRunner(provider, sims, sim_repo, conversations=None)


# ---- clock ---------------------------------------------------------------------

def test_clock_created_with_sane_defaults(sims, cid):
    clock = sims.clock(cid)
    assert clock["enabled"] == 0 and clock["tick_minutes"] == 60
    assert clock["tick_count"] == 0
    # idempotent: second call returns the same row
    assert sims.clock(cid)["story_time"] == clock["story_time"]


def test_configure_validates(sims, cid):
    with pytest.raises(SimConfigError):
        sims.configure(cid, tick_minutes=0)
    with pytest.raises(SimConfigError):
        sims.configure(cid, tick_minutes=1441)
    with pytest.raises(SimConfigError):
        sims.configure(cid, tick_interval_seconds=10)
    with pytest.raises(SimulationError):
        sims.configure(cid, story_time="not-a-time")
    clock = sims.configure(cid, tick_minutes=30, enabled=True)
    assert clock["tick_minutes"] == 30 and clock["enabled"] == 1


def test_get_clock_if_exists_does_not_create(sims, cid):
    assert sims.get_clock_if_exists(9999) is None


# ---- tick --------------------------------------------------------------------------

def test_tick_stores_pending_and_advances_clock(sims, sim_repo, service, cid):
    sims.configure(cid, story_time="2026-01-01T08:00", tick_minutes=60)
    provider = MockProvider([_reply(
        {"text": "Market bells ring early.", "importance": 2},
        {"text": "A ship puts out from the harbour.", "importance": 3},
    )])
    stored = runner_for(sims, sim_repo, provider, service).tick(1)
    assert len(stored) == 2
    assert all(row["status"] == "pending" for row in stored)
    clock = sims.clock(cid)
    assert clock["story_time"] == "2026-01-01T09:00"
    assert clock["tick_count"] == 1
    assert clock["last_tick_at"] is not None


def test_tick_empty_events_still_advances(sims, sim_repo, service, cid):
    sims.configure(cid, story_time="2026-01-01T08:00", tick_minutes=15)
    stored = runner_for(sims, sim_repo, MockProvider([_reply()]), service).tick(1)
    assert stored == []
    assert sims.clock(cid)["story_time"] == "2026-01-01T08:15"


def test_tick_invalid_twice_leaves_clock_untouched(sims, sim_repo, service, cid):
    sims.configure(cid, story_time="2026-01-01T08:00")
    provider = MockProvider(["junk", "still junk"])
    with pytest.raises(SimulationError):
        runner_for(sims, sim_repo, provider, service).tick(1)
    clock = sims.clock(cid)
    assert clock["story_time"] == "2026-01-01T08:00" and clock["tick_count"] == 0
    assert sims.pending(cid) == []


def test_tick_retries_once_with_feedback(sims, sim_repo, service, cid):
    provider = MockProvider(["not json", _reply(
        {"text": "Owls trade coins at the well.", "importance": 1},
    )])
    stored = runner_for(sims, sim_repo, provider, service).tick(1)
    assert len(provider.calls) == 2 and len(stored) == 1
    assert provider.calls[1]["response_format"]["json_schema"]["strict"] is True


# ---- review ---------------------------------------------------------------------------

def test_approve_becomes_recallable_memory(sims, sim_repo, service, cid):
    memories = MemoryService(MemoryRepository(sim_repo._conn))
    sims.configure(cid, story_time="2026-01-01T08:00")
    runner_for(sims, sim_repo, MockProvider([_reply(
        {"text": "The east gate flooded overnight.", "importance": 4},
    )]), service).tick(1)
    event = sims.pending(cid)[0]
    memory_id = sims.approve(event["id"])
    memory = memories.get(memory_id)
    assert memory.kind == "event" and memory.source == "simulation"
    assert memory.status == "accepted"
    hits = memories.search(1, "flooded")
    assert any(h.id == memory_id for h in hits)  # findable via FTS


def test_approve_twice_rejected(sims, sim_repo, service, cid):
    sims.configure(cid)
    runner_for(sims, sim_repo, MockProvider([_reply(
        {"text": "Fog.", "importance": 1},
    )]), service).tick(1)
    event = sims.pending(cid)[0]
    sims.approve(event["id"])
    with pytest.raises(SimulationError):
        sims.approve(event["id"])


def test_reject_keeps_audit(sims, sim_repo, service, cid):
    sims.configure(cid)
    runner_for(sims, sim_repo, MockProvider([_reply(
        {"text": "A comet appears.", "importance": 2},
    )]), service).tick(1)
    event = sims.pending(cid)[0]
    sims.reject(event["id"])
    assert sims.pending(cid) == []
    row = sim_repo.get_event(event["id"])
    assert row["status"] == "rejected" and row["resolved_at"] is not None


def test_approve_missing_event(sims, cid):
    with pytest.raises(EventNotFound):
        sims.approve(999)


# ---- TurnSlot --------------------------------------------------------------------------

def test_slot_exclusion():
    slot = TurnSlot()
    assert slot.try_acquire()
    assert slot.busy and not slot.try_acquire()
    slot.release()
    assert not slot.busy and slot.try_acquire()
    slot.release()


def test_blocking_acquire_waits_for_release():
    slot = TurnSlot()
    assert slot.try_acquire()
    order = []

    def story():
        slot.acquire()
        order.append("story-in")
        slot.release()

    worker = threading.Thread(target=story)
    worker.start()
    time.sleep(0.15)
    assert order == []           # still waiting on the tick
    slot.release()
    worker.join(timeout=2)
    assert order == ["story-in"]

"""Extraction: AI suggests, Python validates, human decides. Never auto-apply."""
import json

import pytest

from kairpg.ai.provider import MockProvider
from kairpg.engines.character.service import CharacterService
from kairpg.engines.memory.extraction import ExtractionError, MemoryExtractor
from kairpg.engines.memory.service import MemoryService
from kairpg.storage.repositories import CharacterRepository, MemoryRepository


@pytest.fixture()
def characters(db_conn) -> CharacterService:
    return CharacterService(CharacterRepository(db_conn))


@pytest.fixture()
def memories(db_conn) -> MemoryService:
    return MemoryService(MemoryRepository(db_conn))


def _reply(*items):
    return json.dumps({"memories": list(items)})


HISTORY = [
    {"role": "user", "content": "I pocket the silver key from the desk."},
    {"role": "assistant", "content": "The key is cold in your hand. Vex watches."},
]


def test_extract_stores_pending_with_resolved_character(db_conn, characters, memories, service):
    cid = service.create("Nightfall").id
    vex = characters.create("Vex")
    characters.add_to_campaign(cid, vex.id)
    provider = MockProvider([_reply(
        {"content": "Vex saw the player take the silver key",
         "kind": "event", "character": "Vex", "importance": 4},
    )])
    stored = MemoryExtractor(provider, memories).extract(cid, HISTORY, characters.cast_for(cid))
    assert len(stored) == 1
    m = stored[0]
    assert m.status == "pending" and m.source == "extraction"
    assert m.character_id == vex.id
    # never accepted silently
    assert [x.id for x in memories.pending(cid)] == [m.id]
    assert memories.list(cid, status="accepted") == []


def test_unknown_character_falls_back_to_campaign_scope(db_conn, characters, memories, service):
    cid = service.create("Nightfall").id
    provider = MockProvider([_reply(
        {"content": "Someone mentioned a hidden cellar",
         "kind": "fact", "character": "Nobody", "importance": 2},
    )])
    stored = MemoryExtractor(provider, memories).extract(cid, HISTORY, [])
    assert stored[0].character_id is None


def test_malformed_json_retried_once(db_conn, memories, service):
    cid = service.create("Nightfall").id
    provider = MockProvider(["this is not json", _reply(
        {"content": "The player holds a silver key", "kind": "fact",
         "character": "", "importance": 3},
    )])
    stored = MemoryExtractor(provider, memories).extract(cid, HISTORY, [])
    assert len(provider.calls) == 2
    assert len(stored) == 1


def test_malformed_twice_raises_without_storing(db_conn, memories, service):
    cid = service.create("Nightfall").id
    provider = MockProvider(["garbage one", "still not json"])
    with pytest.raises(ExtractionError):
        MemoryExtractor(provider, memories).extract(cid, HISTORY, [])
    assert memories.list(cid) == []


def test_invalid_importance_rejected_by_validation(db_conn, memories, service):
    cid = service.create("Nightfall").id
    provider = MockProvider([_reply(
        {"content": "way too important", "kind": "fact", "character": "", "importance": 99},
    ), _reply()])  # second (valid, empty) attempt after feedback
    stored = MemoryExtractor(provider, memories).extract(cid, HISTORY, [])
    assert stored == []
    assert len(provider.calls) == 2


def test_fenced_json_is_parsed(db_conn, memories, service):
    cid = service.create("Nightfall").id
    fenced = "```json\n" + _reply({"content": "The tide clock is enchanted",
                                   "kind": "fact", "character": "", "importance": 3}) + "\n```"
    provider = MockProvider([fenced])
    stored = MemoryExtractor(provider, memories).extract(cid, HISTORY, [])
    assert len(stored) == 1


def test_dedupes_against_existing_content(db_conn, memories, service):
    cid = service.create("Nightfall").id
    memories.add(cid, "The player holds a silver key")
    provider = MockProvider([_reply(
        {"content": "the player holds a SILVER key", "kind": "fact",
         "character": "", "importance": 3},
    )])
    stored = MemoryExtractor(provider, memories).extract(cid, HISTORY, [])
    assert stored == []  # casefold duplicate skipped


def test_max_memories_cap(db_conn, memories, service):
    cid = service.create("Nightfall").id
    items = [
        {"content": f"Distinct memory number {i}", "kind": "fact",
         "character": "", "importance": 3}
        for i in range(10)
    ]
    provider = MockProvider([_reply(*items)])
    stored = MemoryExtractor(provider, memories).extract(cid, HISTORY, [], max_memories=6)
    assert len(stored) == 6


def test_requests_strict_json_schema(db_conn, memories, service):
    cid = service.create("Nightfall").id
    provider = MockProvider([_reply()])
    MemoryExtractor(provider, memories).extract(cid, HISTORY, [])
    fmt = provider.calls[0]["response_format"]
    assert fmt["type"] == "json_schema"
    assert fmt["json_schema"]["strict"] is True

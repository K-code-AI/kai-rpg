"""Recall block: canon + per-character privacy at the prompt edge."""
import pytest

from kairpg.ai.provider import MockProvider
from kairpg.core.story import ConversationService, StoryService, TurnCommitted
from kairpg.engines.character.service import CharacterService
from kairpg.engines.memory.recall import build_recall_block, make_recall_provider
from kairpg.engines.memory.service import MemoryService
from kairpg.storage.repositories import (
    CharacterRepository,
    ConversationRepository,
    MemoryRepository,
)


@pytest.fixture()
def characters(db_conn) -> CharacterService:
    return CharacterService(CharacterRepository(db_conn))


@pytest.fixture()
def memories(db_conn) -> MemoryService:
    return MemoryService(MemoryRepository(db_conn))


def _block(memories, characters, cid, text="hello", **kw):
    return build_recall_block(memories, characters, cid, text, **kw)


def test_empty_when_no_memories(memories, characters, service):
    cid = service.create("Nightfall").id
    assert _block(memories, characters, cid) == ""


def test_campaign_memories_in_canon_section(memories, characters, service):
    cid = service.create("Nightfall").id
    memories.add(cid, "The bridge over the Vell is out.")
    block = _block(memories, characters, cid)
    assert "MEMORY — accepted canon" in block
    assert "The bridge over the Vell is out." in block


def test_pending_memories_never_recalled(memories, characters, service):
    cid = service.create("Nightfall").id
    memories.add(cid, "unreviewed suggestion", status="pending", source="extraction")
    assert _block(memories, characters, cid) == ""


def test_personal_memory_appears_under_its_own_character(memories, characters, service):
    cid = service.create("Nightfall").id
    vex = characters.create("Vex")
    characters.add_to_campaign(cid, vex.id)
    memories.add(cid, "Vex hides a key under the floor.", character_id=vex.id)
    block = _block(memories, characters, cid)
    assert "What Vex remembers (private" in block
    assert "Vex hides a key under the floor." in block


def test_personal_memory_excluded_when_character_not_in_cast(memories, characters, service):
    cid = service.create("Nightfall").id
    other_cid = service.create("Elsewhere").id
    vex = characters.create("Vex")
    characters.add_to_campaign(other_cid, vex.id)  # Vex not in Nightfall
    memories.add(cid, "Vex's private fact", character_id=vex.id)
    block = _block(memories, characters, cid)
    assert "Vex's private fact" not in block


def test_personal_memories_isolated_between_characters(memories, characters, service):
    cid = service.create("Nightfall").id
    ann = characters.create("Ann")
    bo = characters.create("Bo")
    characters.add_to_campaign(cid, ann.id)
    characters.add_to_campaign(cid, bo.id)
    memories.add(cid, "ANN-PERSONAL-7", character_id=ann.id)
    memories.add(cid, "BO-PERSONAL-3", character_id=bo.id)
    block = _block(memories, characters, cid)
    ann_section = block.split("What Ann remembers")[1].split("What Bo remembers")[0]
    bo_section = block.split("What Bo remembers")[1]
    assert "ANN-PERSONAL-7" in ann_section and "BO-PERSONAL-3" not in ann_section
    assert "BO-PERSONAL-3" in bo_section and "ANN-PERSONAL-7" not in bo_section


def test_pinned_memory_listed_first(memories, characters, service):
    cid = service.create("Nightfall").id
    a = memories.add(cid, "minor detail")
    b = memories.add(cid, "critical promise")
    memories.pin(b.id)
    block = _block(memories, characters, cid)
    assert block.index("critical promise") < block.index("minor detail")


def test_budget_truncates_block(memories, characters, service):
    cid = service.create("Nightfall").id
    for i in range(30):
        memories.add(cid, f"memory number {i} with a fair amount of text to consume budget")
    block = _block(memories, characters, cid, max_tokens=25)
    assert len(block) < 30 * 70  # not everything fits
    assert block.count("\n- ") < 29


def test_story_turn_includes_recall_block(memories, characters, service, db_conn):
    cid = service.create("Nightfall").id
    memories.add(cid, "The tide clock stopped at midnight.")
    conversations = ConversationService(ConversationRepository(db_conn))
    provider = MockProvider(["The clock hands are frozen."])
    story = StoryService(
        provider, conversations,
        recall_provider=make_recall_provider(memories, characters, max_tokens=500),
    )
    events = list(story.run_turn(cid, "What time is it?", "minimal"))
    assert any(isinstance(e, TurnCommitted) for e in events)
    system_prompt = provider.calls[0]["messages"][0]["content"]
    assert "MEMORY — accepted canon" in system_prompt
    assert "The tide clock stopped at midnight." in system_prompt


def test_searched_memory_ranks_above_unrelated(memories, characters, service):
    cid = service.create("Nightfall").id
    memories.add(cid, "A dragon sleeps beneath the mountain.", importance=1)
    memories.add(cid, "The player bought bread at the market.", importance=5)
    block = _block(memories, characters, cid, "tell me about the dragon")
    # both are canon so both appear; the searched one must come first
    assert block.index("dragon") < block.index("bread")

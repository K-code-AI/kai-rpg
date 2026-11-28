"""World block in the story prompt: header, lore, budget, per-world isolation."""
import pytest

from kairpg.ai.provider import MockProvider
from kairpg.core.story import ConversationService, StoryService, TurnCommitted
from kairpg.engines.world.prompt import build_world_block, make_world_provider
from kairpg.engines.world.service import WorldService
from kairpg.storage.repositories import ConversationRepository, WorldRepository


@pytest.fixture()
def worlds(db_conn) -> WorldService:
    return WorldService(WorldRepository(db_conn))


def _block(worlds, service, cid, text="hello", **kw):
    return build_world_block(worlds, service, cid, text, **kw)


def test_no_world_no_block(worlds, service):
    cid = service.create("Nightfall").id
    assert _block(worlds, service, cid) == ""


def test_header_and_entries(worlds, service):
    cid = service.create("Nightfall").id
    w = worlds.create("Aetheris", genre="dark fantasy", tone="grim",
                      description="A drowned kingdom.")
    service.assign_world(cid, w.id)
    worlds.add_entry(w.id, "location", "Vell River", summary="cold and deep")
    block = _block(worlds, service, cid)
    assert "WORLD — Aetheris" in block
    assert "dark fantasy" in block and "grim" in block
    assert "A drowned kingdom." in block
    assert "[location] Vell River: cold and deep" in block


def test_matched_entry_first(worlds, service):
    cid = service.create("Nightfall").id
    w = worlds.create("A")
    service.assign_world(cid, w.id)
    worlds.add_entry(w.id, "item", "Silver key", summary="opens the cellar")
    worlds.add_entry(w.id, "location", "Beacon tower", summary="guides ships")
    block = _block(worlds, service, cid, "climb the beacon tower")
    assert block.index("Beacon tower") < block.index("Silver key")


def test_budget_truncates(worlds, service):
    cid = service.create("Nightfall").id
    w = worlds.create("A", description="x" * 300)
    service.assign_world(cid, w.id)
    for i in range(40):
        worlds.add_entry(w.id, "lore", f"Entry {i}", summary="lots and lots of lore text here")
    block = _block(worlds, service, cid, max_tokens=30)
    assert len(block) <= 30 * 4 + 100  # header may exceed slightly; entries stop at budget
    assert block.count("\n- ") < 39


def test_world_isolation_between_campaigns(worlds, service):
    c1 = service.create("C1").id
    c2 = service.create("C2").id
    w1 = worlds.create("World One")
    w2 = worlds.create("World Two")
    service.assign_world(c1, w1.id)
    service.assign_world(c2, w2.id)
    worlds.add_entry(w1.id, "lore", "ONE-SECRET", summary="for world one")
    worlds.add_entry(w2.id, "lore", "TWO-SECRET", summary="for world two")
    b1, b2 = _block(worlds, service, c1), _block(worlds, service, c2)
    assert "ONE-SECRET" in b1 and "TWO-SECRET" not in b1
    assert "TWO-SECRET" in b2 and "ONE-SECRET" not in b2


def test_story_turn_includes_world_block(worlds, service, db_conn):
    cid = service.create("Nightfall").id
    w = worlds.create("Aetheris", genre="nautical")
    service.assign_world(cid, w.id)
    worlds.add_entry(w.id, "location", "Salt Marsh", summary="sinkholes of brine")
    conversations = ConversationService(ConversationRepository(db_conn))
    provider = MockProvider(["The marsh squelches."])
    story = StoryService(provider, conversations,
                         world_provider=make_world_provider(worlds, service))
    events = list(story.run_turn(cid, "I wade into the salt marsh.", "minimal"))
    assert any(isinstance(e, TurnCommitted) for e in events)
    system_prompt = provider.calls[0]["messages"][0]["content"]
    assert "WORLD — Aetheris" in system_prompt
    assert "Salt Marsh" in system_prompt


def test_all_three_blocks_coexist(worlds, service, db_conn):
    from kairpg.engines.character.service import CharacterService
    from kairpg.engines.memory.service import MemoryService
    from kairpg.engines.character.persona import make_cast_provider
    from kairpg.engines.memory.recall import make_recall_provider
    from kairpg.storage.repositories import CharacterRepository, MemoryRepository

    cid = service.create("Nightfall").id
    characters = CharacterService(CharacterRepository(db_conn))
    memories = MemoryService(MemoryRepository(db_conn))
    vex = characters.create("Vex")
    characters.add_to_campaign(cid, vex.id)
    memories.add(cid, "The moon is hollow.")
    w = worlds.create("Aetheris")
    service.assign_world(cid, w.id)
    worlds.add_entry(w.id, "lore", "Tide doctrine")

    conversations = ConversationService(ConversationRepository(db_conn))
    provider = MockProvider(["ok"])
    story = StoryService(
        provider, conversations,
        cast_provider=make_cast_provider(characters),
        recall_provider=make_recall_provider(memories, characters),
        world_provider=make_world_provider(worlds, service),
    )
    list(story.run_turn(cid, "hello", "minimal"))
    system_prompt = provider.calls[0]["messages"][0]["content"]
    assert "CAST" in system_prompt          # characters
    assert "WORLD — Aetheris" in system_prompt  # world canon
    assert "MEMORY — accepted canon" in system_prompt  # learned facts
    # ordering: cast, then world, then memory
    assert system_prompt.index("CAST") < system_prompt.index("WORLD") < system_prompt.index("MEMORY")

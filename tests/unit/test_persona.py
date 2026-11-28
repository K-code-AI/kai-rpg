"""Persona rendering and the knowledge-isolation guarantee at the prompt edge."""
import pytest

from kairpg.ai.provider import MockProvider
from kairpg.core.story import ConversationService, StoryService, TurnCommitted
from kairpg.engines.character.persona import (
    cast_block,
    make_cast_provider,
    persona_block,
)
from kairpg.engines.character.service import CharacterService
from kairpg.storage.repositories import CharacterRepository, ConversationRepository


@pytest.fixture()
def characters(db_conn) -> CharacterService:
    return CharacterService(CharacterRepository(db_conn))


def test_persona_block_includes_fields_and_own_knowledge(characters):
    vex = characters.create("Vex", role="companion", personality="cynical",
                            speech="clipped sentences")
    block = persona_block(vex, ["the gate code is 7"])
    assert "Vex (companion)" in block
    assert "Personality: cynical" in block
    assert "Speech: clipped sentences" in block
    assert "Knows: the gate code is 7" in block


def test_persona_block_says_nothing_when_no_knowledge(characters):
    vex = characters.create("Vex")
    assert "Knows: (nothing notable yet)" in persona_block(vex, [])


def test_cast_block_empty_for_empty_cast():
    assert cast_block([]) == ""


def test_cast_block_distinct_personas(characters):
    vex = characters.create("Vex", personality="cynical")
    mira = characters.create("Mira", personality="warm")
    block = cast_block([(vex, ["Vex-only secret"]), (mira, [])])
    assert "Vex" in block and "Mira" in block
    # Mira's persona must not carry Vex's secret
    mira_section = block.split("Mira (npc)")[1]
    assert "Vex-only secret" not in mira_section


def test_make_cast_provider_scopes_to_campaign(characters, service):
    campaign = service.create("Nightfall")
    other = service.create("Elsewhere")
    vex = characters.create("Vex")
    mira = characters.create("Mira")
    characters.add_to_campaign(campaign.id, vex.id)
    characters.add_to_campaign(other.id, mira.id)
    characters.add_knowledge(vex.id, "Vex knows the tide clock")
    characters.add_knowledge(mira.id, "Mira knows the tide clock is a lie")

    provider_fn = make_cast_provider(characters)
    block = provider_fn(campaign.id)
    assert "Vex" in block and "Vex knows the tide clock" in block
    assert "Mira" not in block  # Mira is not in this campaign's cast
    assert provider_fn(service.create("Empty").id) == ""


def test_story_turn_embeds_cast_in_system_prompt(characters, service, db_conn):
    campaign = service.create("Nightfall")
    vex = characters.create("Vex", personality="gruff")
    characters.add_to_campaign(campaign.id, vex.id)
    characters.add_knowledge(vex.id, "the bridge is out")

    conversations = ConversationService(ConversationRepository(db_conn))
    provider = MockProvider(["Vex grunts by the broken rail."])
    story = StoryService(provider, conversations,
                         cast_provider=make_cast_provider(characters))
    events = list(story.run_turn(campaign.id, "I cross the bridge.", "minimal"))
    assert any(isinstance(e, TurnCommitted) for e in events)

    system_prompt = provider.calls[0]["messages"][0]["content"]
    assert "Vex" in system_prompt
    assert "gruff" in system_prompt
    assert "the bridge is out" in system_prompt


def test_story_prompt_never_leaks_other_character_knowledge(characters, service, db_conn):
    campaign = service.create("Nightfall")
    # cast renders name-sorted: Ann before Bo
    ann = characters.create("Ann")
    bo = characters.create("Bo")
    characters.add_to_campaign(campaign.id, ann.id)
    characters.add_to_campaign(campaign.id, bo.id)
    characters.add_knowledge(ann.id, "ANN-SECRET-42")
    characters.add_knowledge(bo.id, "BO-SECRET-99")

    conversations = ConversationService(ConversationRepository(db_conn))
    provider = MockProvider(["ok"])
    story = StoryService(provider, conversations,
                         cast_provider=make_cast_provider(characters))
    list(story.run_turn(campaign.id, "hello", "minimal"))

    system_prompt = provider.calls[0]["messages"][0]["content"]
    ann_section = system_prompt.split("Ann (npc)")[1].split("Bo (npc)")[0]
    bo_section = system_prompt.split("Bo (npc)")[1]
    assert "ANN-SECRET-42" in ann_section and "BO-SECRET-99" not in ann_section
    assert "BO-SECRET-99" in bo_section and "ANN-SECRET-42" not in bo_section

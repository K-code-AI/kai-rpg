"""Character service: CRUD, validation, per-character knowledge, cast."""
import pytest

from kairpg.engines.character.service import (
    CharacterError,
    CharacterNotFound,
    CharacterService,
    DuplicateCharacterName,
    InvalidCharacterName,
    InvalidRole,
    validate_name,
    validate_role,
)
from kairpg.storage.db import open_database
from kairpg.storage.repositories import CharacterRepository


@pytest.fixture()
def characters(db_conn) -> CharacterService:
    return CharacterService(CharacterRepository(db_conn))


# ---- validation -------------------------------------------------------------


def test_validate_name_rules():
    assert validate_name("  Vex  ") == "Vex"
    with pytest.raises(InvalidCharacterName):
        validate_name("   ")
    with pytest.raises(InvalidCharacterName):
        validate_name("x" * 81)
    with pytest.raises(InvalidCharacterName):
        validate_name("bad\nname")


def test_validate_role_rules():
    assert validate_role("NPC") == "npc"
    with pytest.raises(InvalidRole):
        validate_role("dragon")


# ---- CRUD --------------------------------------------------------------------


def test_create_get_list(characters):
    vex = characters.create("Vex", role="companion", personality="cynical", speech="clipped")
    assert vex.id > 0 and vex.role == "companion"
    assert characters.get(vex.id) == vex
    assert [c.name for c in characters.list()] == ["Vex"]


def test_duplicate_name_rejected(characters):
    characters.create("Vex")
    with pytest.raises(DuplicateCharacterName):
        characters.create("vex")  # names are unique case-insensitively
    with pytest.raises(DuplicateCharacterName):
        characters.create("Vex")


def test_update_merges_fields(characters):
    vex = characters.create("Vex", personality="cynical", fears="deep water")
    updated = characters.update(vex.id, personality="warmed", emotional_state="hopeful")
    assert updated.personality == "warmed"
    assert updated.fears == "deep water"  # untouched field survives
    assert updated.emotional_state == "hopeful"


def test_update_rename_and_conflict(characters):
    vex = characters.create("Vex")
    characters.create("Mira")
    renamed = characters.update(vex.id, name="Vexia")
    assert renamed.name == "Vexia"
    with pytest.raises(DuplicateCharacterName):
        characters.update(vex.id, name="Mira")


def test_get_missing_raises(characters):
    with pytest.raises(CharacterNotFound):
        characters.get(999)


def test_delete_removes_character_and_knowledge(characters):
    vex = characters.create("Vex")
    characters.add_knowledge(vex.id, "the gate code is 7")
    characters.delete(vex.id)
    with pytest.raises(CharacterNotFound):
        characters.get(vex.id)
    conn = characters._repo._conn
    assert conn.execute("SELECT COUNT(*) FROM character_knowledge").fetchone()[0] == 0


def test_persistence_across_reopen(tmp_path):
    path = tmp_path / "chars.db"
    conn = open_database(path)
    svc = CharacterService(CharacterRepository(conn))
    vex = svc.create("Vex", personality="cynical")
    svc.add_knowledge(vex.id, "knows the gate code")
    conn.close()

    conn2 = open_database(path)
    svc2 = CharacterService(CharacterRepository(conn2))
    reloaded = svc2.get(vex.id)
    assert reloaded.personality == "cynical"
    assert [f.fact for f in svc2.knowledge_for(vex.id)] == ["knows the gate code"]
    conn2.close()


# ---- knowledge isolation ------------------------------------------------------


def test_knowledge_is_per_character(characters):
    vex = characters.create("Vex")
    mira = characters.create("Mira")
    characters.add_knowledge(vex.id, "Vex hides a key")
    assert [f.fact for f in characters.knowledge_for(vex.id)] == ["Vex hides a key"]
    assert characters.knowledge_for(mira.id) == []


def test_knowledge_add_is_idempotent(characters):
    vex = characters.create("Vex")
    first = characters.add_knowledge(vex.id, "same fact")
    again = characters.add_knowledge(vex.id, "same fact")
    assert first.id == again.id
    assert len(characters.knowledge_for(vex.id)) == 1


def test_knowledge_empty_fact_rejected(characters):
    vex = characters.create("Vex")
    with pytest.raises(CharacterError):
        characters.add_knowledge(vex.id, "   ")


def test_knowledge_requires_existing_character(characters):
    with pytest.raises(CharacterNotFound):
        characters.add_knowledge(999, "orphan fact")


def test_remove_knowledge(characters):
    vex = characters.create("Vex")
    fact = characters.add_knowledge(vex.id, "temporary")
    assert characters.remove_knowledge(fact.id) is True
    assert characters.knowledge_for(vex.id) == []
    assert characters.remove_knowledge(fact.id) is False


# ---- campaign cast -------------------------------------------------------------


def test_cast_add_list_remove(characters, service):
    campaign = service.create("Nightfall")
    vex = characters.create("Vex")
    characters.add_to_campaign(campaign.id, vex.id)
    characters.add_to_campaign(campaign.id, vex.id)  # idempotent
    assert [c.id for c in characters.cast_for(campaign.id)] == [vex.id]
    characters.remove_from_campaign(campaign.id, vex.id)
    assert characters.cast_for(campaign.id) == []


def test_cast_remove_when_absent_raises(characters, service):
    campaign = service.create("Nightfall")
    vex = characters.create("Vex")
    with pytest.raises(CharacterError):
        characters.remove_from_campaign(campaign.id, vex.id)


def test_cast_scoped_per_campaign(characters, service):
    a, b = service.create("A"), service.create("B")
    vex = characters.create("Vex")
    characters.add_to_campaign(a.id, vex.id)
    assert characters.cast_for(a.id) and not characters.cast_for(b.id)


def test_delete_character_removes_cast_links(characters, service):
    campaign = service.create("Nightfall")
    vex = characters.create("Vex")
    characters.add_to_campaign(campaign.id, vex.id)
    characters.delete(vex.id)
    assert characters.cast_for(campaign.id) == []

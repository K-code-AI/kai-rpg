"""Campaign export/import: round-trip equality, collisions, rollback."""
import json
import random

import pytest

from kairpg.core.campaigns import CampaignService
from kairpg.core.portable import (
    ImportCollision,
    PortableError,
    export_campaign,
    import_campaign,
    load_document,
    validate_document,
    write_document,
)
from kairpg.core.story import ConversationService
from kairpg.engines.character.service import CharacterService
from kairpg.engines.mechanics.changes import Change, StateChangeService
from kairpg.engines.mechanics.service import DiceService, MechanicsService
from kairpg.engines.memory.service import MemoryService
from kairpg.engines.simulation.service import SimulationService
from kairpg.engines.world.service import WorldService
from kairpg.storage.db import open_database
from kairpg.storage.repositories import (
    CampaignRepository,
    CharacterRepository,
    ConversationRepository,
    MechanicsRepository,
    MemoryRepository,
    SimRepository,
    WorldRepository,
)


import re

_TURN_PREFIX = re.compile(r"^imp\d+-")


def strip_volatile(value):
    """Recursively drop timestamps and the intentional impN- turn-id prefix."""
    if isinstance(value, str):
        return _TURN_PREFIX.sub("", value)
    if isinstance(value, dict):
        return {k: strip_volatile(v) for k, v in value.items()
                if not (k.endswith("_at") or k == "exported_at")}
    if isinstance(value, list):
        return [strip_volatile(v) for v in value]
    return value


@pytest.fixture()
def rich(db_conn, service):
    """A campaign touching every exportable table."""
    conversations = ConversationService(ConversationRepository(db_conn))
    characters = CharacterService(CharacterRepository(db_conn))
    memories = MemoryService(MemoryRepository(db_conn))
    worlds = WorldService(WorldRepository(db_conn))
    mrepo = MechanicsRepository(db_conn)
    mechanics = MechanicsService(mrepo)
    dice = DiceService(mrepo)
    sims = SimulationService(SimRepository(db_conn), memories, service)

    campaign = service.create("Nightfall")
    world = worlds.create("Ashford", genre="gothic", tone="bleak",
                          description="Fog and old debts.")
    worlds.add_entry(world.id, "location", "The Mill", "A burning ruin.")
    worlds.add_entry(world.id, "faction", "Ash Wardens", "Tax the dark.")
    service.assign_world(campaign.id, world.id)

    conv = conversations.ensure_for_campaign(campaign.id)
    conversations.commit_turn(conv.id, "t1", "I approach the mill.",
                              "Smoke curls from the broken roof.", "novel")
    conversations.commit_turn(conv.id, "t2", "Pocket the key.",
                              "The brass key is yours.", "novel")

    vex = characters.create("Vex", role="companion", personality="dry")
    characters.add_knowledge(vex.id, "The mill burned last winter.")
    characters.add_to_campaign(campaign.id, vex.id)
    mira = characters.create("Mira", role="npc")
    characters.add_to_campaign(campaign.id, mira.id)

    memories.add(campaign.id, "The warden owes the player a debt.", importance=4)
    memories.add(campaign.id, "Vex fears open water.", character_id=vex.id,
                 kind="fact", source="extraction")

    mechanics.set_stat(vex.id, "agility", 15)
    mechanics.add_item(campaign.id, "Lantern")
    mechanics.add_item(campaign.id, "Brass key", character_id=vex.id, quantity=2)
    dice.roll(campaign.id, "4d6kh3", reason="stat roll", turn_id="t1",
              rng=random.Random(3))

    changes = StateChangeService(mrepo, mechanics,
                                 lambda cid, name: vex.id if name == "Vex" else None)
    row = changes.propose(campaign.id, Change(op="stat_delta", target="Vex",
                                              key="agility", amount=-1))
    changes.apply_pending(row["id"])

    sims.configure(campaign.id, story_time="2026-01-01T18:00", tick_minutes=90,
                   enabled=True)
    sim_repo = SimRepository(db_conn)
    event = sim_repo.add_event(campaign.id, 1, "Fog thickens over the moor.", 2)
    sims.approve(event["id"])
    sim_repo.add_event(campaign.id, 2, "A stranger asks about the mill.", 3)

    return campaign.id


def test_export_shape(db_conn, rich):
    doc = export_campaign(db_conn, rich)
    assert doc["schema_version"] == 1 and doc["app"] == "kai-rpg"
    assert doc["campaign"]["name"] == "Nightfall"
    assert doc["world"]["name"] == "Ashford" and len(doc["world"]["entries"]) == 2
    assert len(doc["conversations"]) == 1 and len(doc["conversations"][0]["messages"]) == 4
    assert {c["name"] for c in doc["characters"]} == {"Vex", "Mira"}
    assert len(doc["memories"]) == 3  # 2 manual + 1 approved sim event
    vex_mem = [m for m in doc["memories"] if m["character_name"]]
    assert vex_mem[0]["character_name"] == "Vex"
    assert doc["mechanics"]["stats"] == [{"character_name": "Vex",
                                          "stat_key": "agility", "value": 14}]  # -1 applied
    assert len(doc["mechanics"]["inventory"]) == 2
    assert len(doc["mechanics"]["dice_log"]) == 1
    assert doc["mechanics"]["state_changes"][0]["status"] == "applied"
    assert doc["simulation"]["clock"]["story_time"] == "2026-01-01T18:00"
    assert len(doc["simulation"]["events"]) == 2
    applied = [e for e in doc["simulation"]["events"] if e["status"] == "applied"]
    assert applied[0]["memory_ref"] is not None


def test_round_trip_fresh_db(tmp_path, db_conn, rich):
    doc = export_campaign(db_conn, rich)
    target = open_database(tmp_path / "target.db")
    try:
        summary = import_campaign(target, doc)
        assert summary["name"] == "Nightfall"
        assert summary["messages"] == 4 and summary["memories"] == 3
        assert summary["sim_events"] == 2 and summary["world_created"]
        doc2 = export_campaign(target, summary["campaign_id"])
        assert strip_volatile(doc2) == strip_volatile(doc)
    finally:
        target.close()


def test_json_file_round_trip(tmp_path, db_conn, rich):
    doc = export_campaign(db_conn, rich)
    path = write_document(doc, tmp_path / "nightfall.kairpg.json")
    reloaded = load_document(path)
    target = open_database(tmp_path / "target2.db")
    try:
        summary = import_campaign(target, reloaded)
        assert summary["campaign_id"] == 1
    finally:
        target.close()


def test_campaign_name_collision(tmp_path, db_conn, rich):
    doc = export_campaign(db_conn, rich)
    with pytest.raises(ImportCollision):
        import_campaign(db_conn, doc)  # same DB: Nightfall exists
    from kairpg.core.campaigns import InvalidCampaignName
    with pytest.raises(InvalidCampaignName):
        import_campaign(db_conn, doc, new_name="  ")  # empty after strip


def test_world_name_collision(tmp_path, db_conn, rich):
    doc = export_campaign(db_conn, rich)
    target = open_database(tmp_path / "target3.db")
    try:
        WorldService(WorldRepository(target)).create("Ashford")  # name squat
        with pytest.raises(ImportCollision):
            import_campaign(target, doc)
        # nothing partial survived
        assert target.execute("SELECT COUNT(*) c FROM campaign").fetchone()["c"] == 0
    finally:
        target.close()


def test_bad_row_rolls_back_everything(tmp_path, db_conn, rich):
    doc = export_campaign(db_conn, rich)
    doc["memories"][0]["kind"] = "nonsense"  # passes Pydantic, fails CHECK
    target = open_database(tmp_path / "target4.db")
    try:
        with pytest.raises(Exception):
            import_campaign(target, doc)
        for table in ("campaign", "world", "memory", "character"):
            assert target.execute(f"SELECT COUNT(*) c FROM {table}").fetchone()["c"] == 0
    finally:
        target.close()


def test_character_reuse_and_knowledge_dedupe(tmp_path, db_conn, rich):
    doc = export_campaign(db_conn, rich)
    # second campaign sharing the character: import into the same target DB
    target = open_database(tmp_path / "target5.db")
    try:
        first = import_campaign(target, doc)
        import copy
        doc2 = copy.deepcopy(doc)
        doc2["world"] = None  # second campaign shares the DB; world already there
        second = import_campaign(target, doc2, new_name="Nightfall II")
        # Vex/Mira were reused, not duplicated (global characters)
        count = target.execute("SELECT COUNT(*) c FROM character").fetchone()["c"]
        assert count == 2
        facts = target.execute(
            "SELECT COUNT(*) c FROM character_knowledge").fetchone()["c"]
        assert facts == 1  # knowledge UNIQUE deduped on second import
        assert first["knowledge_added"] == 1 and second["knowledge_added"] == 0
        # existing persona was not overwritten: still exactly one Vex row
        vex = target.execute(
            "SELECT personality FROM character WHERE name='Vex'").fetchone()
        assert vex["personality"] == "dry"
    finally:
        target.close()


def test_document_validation_rejects_garbage():
    with pytest.raises(PortableError):
        validate_document([1, 2, 3])
    with pytest.raises(PortableError):
        validate_document({"schema_version": 99})
    with pytest.raises(PortableError):
        validate_document({"schema_version": 1})  # campaign missing
    with pytest.raises(PortableError):
        validate_document({"schema_version": 1, "campaign": {"name": "X"},
                           "conversations": "nope"})


def test_unknown_schema_version_message(tmp_path, db_conn):
    path = tmp_path / "old.json"
    path.write_text(json.dumps({"schema_version": 2, "campaign": {}}))
    with pytest.raises(PortableError) as excinfo:
        load_document(path)
    assert "schema_version" in str(excinfo.value)


def test_missing_campaign_export(db_conn):
    with pytest.raises(PortableError):
        export_campaign(db_conn, 4242)

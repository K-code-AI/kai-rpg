"""World service: worlds, lore entries, validation, assignment, FTS."""
import pytest

from kairpg.core.campaigns import CampaignError, CampaignService
from kairpg.engines.world.service import (
    DuplicateEntryName,
    DuplicateWorldName,
    EntryNotFound,
    InvalidEntryKind,
    InvalidWorldName,
    WorldError,
    WorldNotFound,
    WorldService,
)
from kairpg.storage.db import open_database
from kairpg.storage.repositories import CampaignRepository, WorldRepository


@pytest.fixture()
def worlds(db_conn) -> WorldService:
    return WorldService(WorldRepository(db_conn))


# ---- worlds ----------------------------------------------------------------


def test_create_get_list(worlds):
    w = worlds.create("Aetheris", genre="dark fantasy", tone="melancholic")
    assert w.id > 0
    assert worlds.get(w.id) == w
    assert [x.name for x in worlds.list()] == ["Aetheris"]


def test_name_validation(worlds):
    with pytest.raises(InvalidWorldName):
        worlds.create("   ")
    with pytest.raises(InvalidWorldName):
        worlds.create("x" * 121)


def test_duplicate_name_case_insensitive(worlds):
    worlds.create("Aetheris")
    with pytest.raises(DuplicateWorldName):
        worlds.create("aetheris")


def test_update_world(worlds):
    w = worlds.create("Aetheris", genre="fantasy")
    updated = worlds.update(w.id, tone="grim")
    assert updated.genre == "fantasy" and updated.tone == "grim"
    with pytest.raises(WorldNotFound):
        worlds.update(999, name="x")


def test_delete_world(worlds):
    w = worlds.create("Doomed")
    worlds.delete(w.id)
    with pytest.raises(WorldNotFound):
        worlds.get(w.id)


def test_persistence_across_reopen(tmp_path):
    path = tmp_path / "w.db"
    conn = open_database(path)
    svc = WorldService(WorldRepository(conn))
    w = svc.create("Aetheris", genre="fantasy")
    svc.add_entry(w.id, "location", "Vell River", summary="a cold river")
    conn.close()
    conn2 = open_database(path)
    svc2 = WorldService(WorldRepository(conn2))
    assert svc2.get(w.id).genre == "fantasy"
    assert svc2.list_entries(w.id)[0].name == "Vell River"
    conn2.close()


# ---- entries -----------------------------------------------------------------


def test_add_list_entries(worlds):
    w = worlds.create("Aetheris")
    e = worlds.add_entry(w.id, "Location", "Vell River", summary="cold", details="long")
    assert e.kind == "location"  # normalized
    listed = worlds.list_entries(w.id)
    assert [x.name for x in listed] == ["Vell River"]


def test_entry_kind_validation(worlds):
    w = worlds.create("Aetheris")
    with pytest.raises(InvalidEntryKind):
        worlds.add_entry(w.id, "creature", "Dragon")
    with pytest.raises(WorldError):
        worlds.add_entry(w.id, "lore", "   ")


def test_entry_unique_per_world(worlds):
    a, b = worlds.create("A").id, worlds.create("B").id
    worlds.add_entry(a, "location", "River")
    with pytest.raises(DuplicateEntryName):
        worlds.add_entry(a, "item", "River")  # same name, same world
    worlds.add_entry(b, "location", "River")  # different world is fine


def test_entry_requires_world(worlds):
    with pytest.raises(WorldNotFound):
        worlds.add_entry(999, "lore", "orphan")


def test_update_and_delete_entry(worlds):
    w = worlds.create("A")
    e = worlds.add_entry(w.id, "lore", "Tide clock", summary="stops at midnight")
    updated = worlds.update_entry(e.id, summary="shattered")
    assert updated.summary == "shattered"
    worlds.delete_entry(e.id)
    with pytest.raises(EntryNotFound):
        worlds.get_entry(e.id)


def test_kind_filter(worlds):
    w = worlds.create("A")
    worlds.add_entry(w.id, "location", "River")
    worlds.add_entry(w.id, "item", "Key")
    assert [e.kind for e in worlds.list_entries(w.id, "item")] == ["item"]


# ---- FTS ---------------------------------------------------------------------


def test_entry_fts_search(worlds):
    w = worlds.create("A")
    worlds.add_entry(w.id, "location", "The lighthouse", summary="guides ships home")
    worlds.add_entry(w.id, "item", "Silver key", summary="opens the cellar")
    hits = worlds.search_entries(w.id, "lighthouse ships")
    assert hits and hits[0].name == "The lighthouse"


def test_entry_fts_scoped_to_world(worlds):
    a, b = worlds.create("A").id, worlds.create("B").id
    worlds.add_entry(a, "location", "Beacon tower")
    assert worlds.search_entries(b, "beacon") == []


# ---- campaign assignment -------------------------------------------------------


def test_assign_and_clear_world(db_conn, worlds):
    campaigns = CampaignService(CampaignRepository(db_conn))
    w = worlds.create("Aetheris")
    c = campaigns.create("Nightfall")
    assert c.world_id is None
    updated = campaigns.assign_world(c.id, w.id)
    assert updated.world_id == w.id
    assert campaigns.get(c.id).world_id == w.id
    campaigns.assign_world(c.id, None)
    assert campaigns.get(c.id).world_id is None


def test_assign_unknown_world_raises(db_conn, worlds):
    campaigns = CampaignService(CampaignRepository(db_conn))
    c = campaigns.create("Nightfall")
    with pytest.raises(CampaignError):
        campaigns.assign_world(c.id, 999)


def test_delete_world_nulls_campaign_reference(db_conn, worlds):
    campaigns = CampaignService(CampaignRepository(db_conn))
    w = worlds.create("Aetheris")
    c = campaigns.create("Nightfall")
    campaigns.assign_world(c.id, w.id)
    worlds.delete(w.id)
    assert campaigns.get(c.id).world_id is None  # SET NULL cascade


def test_delete_world_removes_entries(db_conn, worlds):
    w = worlds.create("Aetheris")
    worlds.add_entry(w.id, "lore", "some lore")
    worlds.delete(w.id)
    conn = db_conn
    assert conn.execute("SELECT COUNT(*) FROM world_entry").fetchone()[0] == 0

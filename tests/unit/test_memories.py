"""Memory service: canon, pending queue, FTS5 search, cascades, persistence."""
import pytest

from kairpg.engines.memory.model import Memory
from kairpg.engines.memory.service import (
    MemoryError,
    MemoryNotFound,
    MemoryService,
)
from kairpg.storage.db import open_database
from kairpg.storage.repositories import (
    CampaignRepository,
    CharacterRepository,
    MemoryRepository,
)
from kairpg.core.campaigns import CampaignService
from kairpg.engines.character.service import CharacterService


@pytest.fixture()
def memories(db_conn) -> MemoryService:
    return MemoryService(MemoryRepository(db_conn))


@pytest.fixture()
def campaign(service) -> int:
    return service.create("Nightfall").id


# ---- add / validate -----------------------------------------------------------


def test_add_and_get(memories, campaign):
    m = memories.add(campaign, "The bridge collapsed in the storm.", importance=4)
    assert m.id > 0 and m.status == "accepted" and m.source == "manual"
    assert memories.get(m.id) == m


def test_validation_rules(memories, campaign):
    with pytest.raises(MemoryError):
        memories.add(campaign, "   ")
    with pytest.raises(MemoryError):
        memories.add(campaign, "x" * 601)
    with pytest.raises(MemoryError):
        memories.add(campaign, "ok", importance=6)
    with pytest.raises(MemoryError):
        memories.add(campaign, "ok", kind="rumor")
    with pytest.raises(MemoryError):
        memories.add(campaign, "ok", status="maybe")


def test_add_requires_existing_campaign(memories):
    with pytest.raises(MemoryError):
        memories.add(999, "ghost fact")


# ---- pending queue --------------------------------------------------------------


def test_pending_flow_accept_and_reject(memories, campaign):
    m = memories.add(campaign, "suggested thing", status="pending", source="extraction")
    assert [x.id for x in memories.pending(campaign)] == [m.id]
    accepted = memories.resolve(m.id, accept=True)
    assert accepted.status == "accepted"
    with pytest.raises(MemoryError):
        memories.resolve(m.id, accept=False)  # already resolved


def test_reject_keeps_row_for_audit(memories, campaign):
    m = memories.add(campaign, "bad suggestion", status="pending", source="extraction")
    rejected = memories.resolve(m.id, accept=False)
    assert rejected.status == "rejected"
    assert memories.get(m.id).status == "rejected"


# ---- pin / remove ---------------------------------------------------------------


def test_pin_orders_first(memories, campaign):
    a = memories.add(campaign, "regular fact")
    b = memories.add(campaign, "pinned fact")
    memories.pin(b.id)
    listed = memories.list(campaign)
    assert listed[0].id == b.id and listed[0].pinned
    memories.pin(b.id, False)
    assert not memories.get(b.id).pinned


def test_remove(memories, campaign):
    m = memories.add(campaign, "temporary")
    memories.remove(m.id)
    with pytest.raises(MemoryNotFound):
        memories.get(m.id)


# ---- FTS5 search -----------------------------------------------------------------


def test_search_finds_relevant_memories(memories, campaign):
    memories.add(campaign, "The bridge over the River Vell collapsed.")
    memories.add(campaign, "Vex carries a silver key.")
    hits = memories.search(campaign, "bridge river")
    assert hits and "bridge" in hits[0].content.lower()
    assert all("silver" not in h.content for h in hits)


def test_search_respects_status(memories, campaign):
    memories.add(campaign, "pending bridge rumor", status="pending", source="extraction")
    assert memories.search(campaign, "bridge") == []
    assert len(memories.search(campaign, "bridge", statuses=("pending",))) == 1


def test_search_scoped_to_campaign(memories, service):
    a = service.create("A").id
    b = service.create("B").id
    memories.add(a, "secret of the lighthouse")
    assert memories.search(b, "lighthouse") == []


def test_search_survives_reopen(tmp_path):
    path = tmp_path / "mem.db"
    conn = open_database(path)
    campaigns = CampaignService(CampaignRepository(conn))
    mem = MemoryService(MemoryRepository(conn))
    cid = campaigns.create("C").id
    mem.add(cid, "The lighthouse keeper vanished on midsummer night.")
    conn.close()

    conn2 = open_database(path)
    mem2 = MemoryService(MemoryRepository(conn2))
    assert mem2.search(cid, "lighthouse keeper")
    conn2.close()


def test_update_content_reindexes_fts(memories, campaign):
    m = memories.add(campaign, "The duke is friendly.")
    memories._repo._conn.execute("UPDATE memory SET content = 'The duke is a traitor.' WHERE id = ?", (m.id,))
    assert memories.search(campaign, "traitor")
    assert memories.search(campaign, "friendly") == []


def test_delete_removes_from_index(memories, campaign):
    m = memories.add(campaign, "unique seahorse fact")
    memories.remove(m.id)
    assert memories.search(campaign, "seahorse") == []


# ---- cascades ---------------------------------------------------------------------


def test_character_delete_removes_personal_memories(db_conn, service):
    chars = CharacterService(CharacterRepository(db_conn))
    mem = MemoryService(MemoryRepository(db_conn))
    cid = service.create("Nightfall").id
    vex = chars.create("Vex")
    mem.add(cid, "private", character_id=vex.id)
    chars.delete(vex.id)
    assert mem.list(cid) == []


def test_campaign_delete_removes_memories(db_conn):
    campaigns = CampaignService(CampaignRepository(db_conn))
    mem = MemoryService(MemoryRepository(db_conn))
    cid = campaigns.create("Doomed").id
    mem.add(cid, "fact")
    campaigns.delete(cid)
    assert mem.list(cid) == []

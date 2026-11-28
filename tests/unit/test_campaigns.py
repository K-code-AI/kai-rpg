import pytest

from kairpg.core.campaigns import (
    CampaignNotFound,
    DuplicateCampaignName,
    InvalidCampaignName,
    validate_name,
)


def test_create_and_get(service):
    campaign = service.create("Nightfall over Toronto", "a rainy heist")
    assert campaign.id > 0
    fetched = service.get(campaign.id)
    assert fetched == campaign
    assert fetched.description == "a rainy heist"


def test_create_strips_whitespace(service):
    campaign = service.create("  Trimmed  ", "  spaced  ")
    assert campaign.name == "Trimmed"
    assert campaign.description == "spaced"


def test_list_orders_by_updated_desc(service):
    first = service.create("First")
    service.create("Second")
    names = [c.name for c in service.list()]
    assert set(names) == {"First", "Second"}
    # age both rows artificially, then touch "First": it must jump to the top
    # (timestamps are millisecond-precision; avoid same-ms ties)
    service._repo._conn.execute("UPDATE campaign SET updated_at = '2000-01-01T00:00:00.000Z'")
    service._repo.touch(first.id)
    assert service.list()[0].id == first.id


def test_duplicate_name_rejected(service):
    service.create("Unique")
    with pytest.raises(DuplicateCampaignName):
        service.create("Unique")


def test_names_validate(service):
    for bad in ("", "   ", "\t\n"):
        with pytest.raises(InvalidCampaignName):
            service.create(bad)
    with pytest.raises(InvalidCampaignName):
        service.create("x" * 200)
    with pytest.raises(InvalidCampaignName):
        service.create("bad\x01name")


def test_validate_name_pure():
    assert validate_name("  Good  ") == "Good"


def test_rename_and_duplicate(service):
    campaign = service.create("Old name")
    renamed = service.rename(campaign.id, "New name")
    assert renamed.name == "New name"
    other = service.create("Other")
    with pytest.raises(DuplicateCampaignName):
        service.rename(other.id, "New name")
    with pytest.raises(CampaignNotFound):
        service.rename(99999, "Nobody")


def test_set_description(service):
    campaign = service.create("Described")
    updated = service.set_description(campaign.id, "  new text  ")
    assert updated.description == "new text"


def test_delete(service):
    campaign = service.create("Doomed")
    service.delete(campaign.id)
    assert service.list() == []
    with pytest.raises(CampaignNotFound):
        service.delete(campaign.id)
    with pytest.raises(CampaignNotFound):
        service.get(campaign.id)


def test_persistence_survives_reopen(tmp_path):
    from kairpg.core.campaigns import CampaignService
    from kairpg.storage.db import open_database
    from kairpg.storage.repositories import CampaignRepository

    db_path = tmp_path / "reopen.db"
    conn = open_database(db_path)
    service = CampaignService(CampaignRepository(conn))
    created = service.create("Survivor", "still here")
    conn.close()

    conn = open_database(db_path)
    service2 = CampaignService(CampaignRepository(conn))
    assert service2.get(created.id).description == "still here"
    conn.close()

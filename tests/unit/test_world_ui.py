"""World dialog offscreen: create/assign worlds, manage entries."""
import pytest

from PySide6.QtWidgets import QDialog, QInputDialog, QMessageBox

from kairpg.core.campaigns import CampaignService
from kairpg.engines.world.service import WorldService
from kairpg.interface.dialogs.world import EntryEditorDialog, WorldDialog
from kairpg.storage.repositories import CampaignRepository, WorldRepository


@pytest.fixture()
def worlds(db_conn) -> WorldService:
    return WorldService(WorldRepository(db_conn))


@pytest.fixture()
def campaigns(db_conn) -> CampaignService:
    return CampaignService(CampaignRepository(db_conn))


def _dialog(qapp, worlds, campaigns, cid):
    return WorldDialog(worlds, campaigns, cid)


def test_create_and_assign_world(qapp, worlds, campaigns, monkeypatch):
    cid = campaigns.create("Nightfall").id
    calls = {"n": 0}

    def fake_get_text(*a, **k):
        calls["n"] += 1
        if calls["n"] == 1:  # the New world name prompt
            return ("Aetheris", QDialog.Accepted)
        return ("", QDialog.Rejected)  # skip the chained edit prompts

    monkeypatch.setattr(QInputDialog, "getText", staticmethod(fake_get_text))
    dialog = _dialog(qapp, worlds, campaigns, cid)
    dialog.new_world()
    created = worlds.list()
    assert [w.name for w in created] == ["Aetheris"]
    for i in range(dialog.world_combo.count()):
        if dialog.world_combo.itemData(i) is not None:
            dialog.world_combo.setCurrentIndex(i)
    dialog.assign_to_campaign()
    assert campaigns.get(cid).world_id == created[0].id


def test_entry_crud_via_dialog(qapp, worlds, campaigns, monkeypatch):
    cid = campaigns.create("Nightfall").id
    w = worlds.create("A")

    dialog = _dialog(qapp, worlds, campaigns, cid)
    for i in range(dialog.world_combo.count()):
        if dialog.world_combo.itemData(i) == w.id:
            dialog.world_combo.setCurrentIndex(i)
    assert dialog.entry_list.count() == 0

    def fake_exec(self):
        self.name_edit.setText("Vell River")
        self.kind_combo.setCurrentText("location")
        self.summary_edit.setPlainText("cold and deep")
        return QDialog.Accepted

    monkeypatch.setattr(EntryEditorDialog, "exec", fake_exec)
    dialog.new_entry()
    assert dialog.entry_list.count() == 1
    assert "Vell River" in dialog.entry_list.item(0).text()
    entry = worlds.list_entries(w.id)[0]
    assert entry.kind == "location" and entry.summary == "cold and deep"


def test_clear_world_from_campaign(qapp, worlds, campaigns):
    cid = campaigns.create("Nightfall").id
    w = worlds.create("A")
    campaigns.assign_world(cid, w.id)
    dialog = _dialog(qapp, worlds, campaigns, cid)
    dialog.clear_from_campaign()
    assert campaigns.get(cid).world_id is None


def test_delete_world_confirms_then_detaches(qapp, worlds, campaigns, monkeypatch):
    cid = campaigns.create("Nightfall").id
    w = worlds.create("Doomed")
    campaigns.assign_world(cid, w.id)
    monkeypatch.setattr(QMessageBox, "question",
                        staticmethod(lambda *a, **k: QMessageBox.Yes))
    dialog = _dialog(qapp, worlds, campaigns, cid)
    for i in range(dialog.world_combo.count()):
        if dialog.world_combo.itemData(i) == w.id:
            dialog.world_combo.setCurrentIndex(i)
    dialog.delete_world()
    assert campaigns.get(cid).world_id is None


def test_entry_editor_requires_name(qapp, monkeypatch):
    warned: list[str] = []
    monkeypatch.setattr(QMessageBox, "warning",
                        staticmethod(lambda *a, **k: warned.append("warned")))
    dialog = EntryEditorDialog(None)
    dialog._on_accept()
    assert warned

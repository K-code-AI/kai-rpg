"""Character editor dialog + cast roster, offscreen."""
import pytest

from PySide6 import QtWidgets

from kairpg.config import Config
from kairpg.core.campaigns import CampaignService
from kairpg.core.story import ConversationService
from kairpg.engines.character.service import CharacterService
from kairpg.interface.dialogs.character_editor import CharacterEditorDialog
from kairpg.interface.main_window import MainWindow
from kairpg.storage.repositories import (
    CampaignRepository,
    CharacterRepository,
    ConversationRepository,
)


@pytest.fixture()
def ctx(db_conn):
    characters = CharacterService(CharacterRepository(db_conn))
    campaigns = CampaignService(CampaignRepository(db_conn))
    conversations = ConversationService(ConversationRepository(db_conn))
    return characters, campaigns, conversations


@pytest.fixture()
def window(qapp, tmp_path, db_conn, ctx):
    characters, campaigns, conversations = ctx
    config = Config(config_path=tmp_path / "c.toml", data_dir=tmp_path)
    win = MainWindow(campaigns, config, None, None, characters)
    yield win, campaigns, characters
    win.deleteLater()


# ---- editor dialog -----------------------------------------------------------


def test_dialog_creates_character_with_knowledge(qapp, ctx):
    characters, _campaigns, _convs = ctx
    dialog = CharacterEditorDialog(characters, None)
    dialog.name_edit.setText("Vex")
    dialog.role_combo.setCurrentText("companion")
    dialog.fields["personality"].setPlainText("cynical")
    dialog.knowledge_input.setText("the gate code is 7")
    dialog._add_fact()
    dialog._on_accept()

    vex = characters.list()[0]
    assert vex.name == "Vex" and vex.role == "companion"
    assert vex.personality == "cynical"
    assert [f.fact for f in characters.knowledge_for(vex.id)] == ["the gate code is 7"]


def test_dialog_empty_name_warns_and_stays(qapp, ctx, monkeypatch):
    characters, _campaigns, _convs = ctx
    warned: list[str] = []
    monkeypatch.setattr(
        QtWidgets.QMessageBox, "warning",
        staticmethod(lambda *a, **k: warned.append(a[2] if len(a) > 2 else "")),
    )
    dialog = CharacterEditorDialog(characters, None)
    dialog._on_accept()
    assert warned and not characters.list()


def test_dialog_edits_and_syncs_knowledge(qapp, ctx):
    characters, _campaigns, _convs = ctx
    vex = characters.create("Vex")
    characters.add_knowledge(vex.id, "old fact")

    dialog = CharacterEditorDialog(characters, vex)
    assert dialog.knowledge_list.count() == 1
    # remove old fact, add a new one
    dialog.knowledge_list.setCurrentRow(0)
    dialog._remove_fact()
    dialog.knowledge_input.setText("new fact")
    dialog._add_fact()
    dialog.fields["fears"].setPlainText("the dark")
    dialog._on_accept()

    reloaded = characters.get(vex.id)
    assert reloaded.fears == "the dark"
    facts = [f.fact for f in characters.knowledge_for(vex.id)]
    assert facts == ["new fact"]


def test_dialog_duplicate_name_warns(qapp, ctx, monkeypatch):
    characters, _campaigns, _convs = ctx
    characters.create("Vex")
    warned: list[str] = []
    monkeypatch.setattr(
        QtWidgets.QMessageBox, "warning",
        staticmethod(lambda *a, **k: warned.append(a[2] if len(a) > 2 else "")),
    )
    dialog = CharacterEditorDialog(characters, None)
    dialog.name_edit.setText("Vex")
    dialog._on_accept()
    assert warned  # duplicate reported, dialog stays open


# ---- roster in the main window -------------------------------------------------


def test_roster_reflects_cast(window, monkeypatch):
    win, campaigns, characters = window
    campaign = campaigns.create("Nightfall")
    vex = characters.create("Vex")
    characters.add_to_campaign(campaign.id, vex.id)
    win.refresh_campaigns(select_id=campaign.id)
    assert win.cast_list.count() == 1
    assert "Vex" in win.cast_list.item(0).text()


def test_roster_empty_without_campaign(window):
    win, _campaigns, _characters = window
    assert win.cast_list.count() == 0


def test_new_character_via_roster(window, monkeypatch):
    win, campaigns, characters = window
    campaign = campaigns.create("Nightfall")
    win.refresh_campaigns(select_id=campaign.id)

    def fake_exec(self):
        self.name_edit.setText("Mira")
        self.knowledge_input.setText("knows the docks")
        self._add_fact()
        self._on_accept()  # real validation + save, as the Ok button would
        return QtWidgets.QDialog.Accepted

    monkeypatch.setattr(CharacterEditorDialog, "exec", fake_exec)
    win.new_character()
    assert win.cast_list.count() == 1
    mira = characters.list()[0]
    assert [f.fact for f in characters.knowledge_for(mira.id)] == ["knows the docks"]


def test_add_existing_character(window, monkeypatch):
    win, campaigns, characters = window
    campaign = campaigns.create("Nightfall")
    vex = characters.create("Vex")
    win.refresh_campaigns(select_id=campaign.id)

    monkeypatch.setattr(
        QtWidgets.QInputDialog, "getItem",
        staticmethod(lambda *a, **k: ("Vex (npc)", True)),
    )
    win.add_existing_character()
    assert win.cast_list.count() == 1


def test_remove_keeps_character(window):
    win, campaigns, characters = window
    campaign = campaigns.create("Nightfall")
    vex = characters.create("Vex")
    characters.add_to_campaign(campaign.id, vex.id)
    win.refresh_campaigns(select_id=campaign.id)
    win.cast_list.setCurrentRow(0)
    win.remove_character_from_cast()
    assert win.cast_list.count() == 0
    assert characters.get(vex.id).name == "Vex"  # still exists globally

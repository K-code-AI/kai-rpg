"""Extra generators: scenario/world config engines + dialogs + library."""
import json

import pytest
from PySide6.QtCore import QThreadPool
from PySide6.QtWidgets import QInputDialog, QLabel

from kairpg.ai.provider import MockProvider
from kairpg.engines.scenario import (
    PRESETS,
    ScenarioConfig,
    extract_json,
    generate_scenario,
    scenario_config_to_json,
    scenario_from_json,
    scenario_to_json,
)
from kairpg.engines.world.service import WorldService
from kairpg.engines.worldgen import CustomRace, WorldConfig, generate_world
from kairpg.interface.dialogs.generator_common import ConfigField
from kairpg.interface.dialogs.scenario_generator import ScenarioGeneratorDialog
from kairpg.interface.dialogs.world_generator import WorldGeneratorDialog
from kairpg.storage.repositories import ScenarioLibraryRepository

_GOOD_SCENARIO = json.dumps({
    "title": "Fog Harbour", "genre": "nautical horror", "tone": "dread",
    "description": "A port town the maps forget.",
    "hook": "You step off the last ferry of the season.",
    "entries": [
        {"kind": "location", "name": "Blackwharf", "summary": "Fog-locked pier."},
        {"kind": "faction", "name": "Tide Guild", "summary": "Smugglers in uniforms."},
        {"kind": "concept", "name": "The Drowned Choir", "summary": "Songs below."},
    ],
    "cast": [{"name": "Sine", "role": "companion", "persona": "Ferrywoman who rowed back twice."}],
})

_GOOD_WORLD = json.dumps({
    "name": "Verdant Collapse", "genre": "solarpunk", "tone": "hopeful",
    "description": "Green ruins and glass gardens.",
    "entries": [
        {"kind": "location", "name": "Canopy City", "summary": "Homes in the boughs.",
         "details": "Suspended walkways, orchard markets."},
        {"kind": "faction", "name": "Rootwardens", "summary": "Garden law.",
         "details": "Prune or be pruned."},
        {"kind": "concept", "name": "The Bloom", "summary": "Fast green.",
         "details": "Consumes steel overnight."},
        {"kind": "item", "name": "Graftkeys", "summary": "Open living doors.",
         "details": "Grown, not forged."},
        {"kind": "lore", "name": "The Concrete Age", "summary": "Before the green.",
         "details": "Ruins everywhere."},
    ],
})


# ---- engine: robust parsing ----------------------------------------------------

def test_extract_json_strips_fences_and_chatter():
    raw = "Sure!\n```json\n{\"a\": {\"b\": 1}}\n```\nHope that helps."
    assert json.loads(extract_json(raw)) == {"a": {"b": 1}}


def test_extract_json_rejects_prose():
    with pytest.raises(ValueError):
        extract_json("no objects here")


def test_generate_scenario_falls_back_when_schema_yields_empty():
    # attempt 1 (strict schema) returns empty — the real-world Strata bug;
    # attempt 2 must drop response_format and parse tolerant JSON.
    provider = MockProvider(["", "Here you go: " + _GOOD_SCENARIO])
    scenario = generate_scenario(provider, "fog harbour")
    assert scenario.title == "Fog Harbour"
    assert provider.calls[0]["response_format"] is not None
    assert provider.calls[1]["response_format"] is None


def test_generate_scenario_honors_config_requirements():
    provider = MockProvider([_GOOD_SCENARIO])
    config = ScenarioConfig(genre="Horror", player_origin="Native to the world",
                            premise="the lighthouse chose you")
    generate_scenario(provider, config=config)
    user = provider.calls[0]["messages"][1]["content"]
    assert "Genre: Horror" in user
    assert "Player origin: Native to the world" in user
    assert "Premise (honor it): the lighthouse chose you" in user


def test_generate_world_lists_races_as_requirements():
    provider = MockProvider([_GOOD_WORLD])
    config = WorldConfig(tech_level="Medieval", magic_system="Forbidden",
                         races=("Elves", "Dwarves"),
                         custom_races=(CustomRace("Mosskin", "tree folk"),))
    world = generate_world(provider, config)
    assert world.name == "Verdant Collapse" and len(world.entries) == 5
    user = provider.calls[0]["messages"][1]["content"]
    assert "Technology level: Medieval" in user
    assert "Magic system: Forbidden" in user
    assert "Elves, Dwarves" in user
    assert "Custom race Mosskin" in user


# ---- shared field widget ---------------------------------------------------------

def test_config_field_value_lock_and_reroll(qapp):
    field = ConfigField("k", "Kind", ("A", "B", "C"), allow_custom=True)
    assert field.value() is None  # AI decides
    field.combo.setCurrentText("B")
    assert field.value() == "B"
    field.combo.setCurrentText("Custom…")
    assert not field.custom_edit.isHidden()
    field.custom_edit.setText("Weird")
    assert field.value() == "Weird"
    field.set_value("A")
    assert field.combo.currentText() == "A"
    seen = set()
    for _ in range(20):
        field.reroll()
        seen.add(field.value())
    assert seen <= {"A", "B", "C", "Weird"} and len(seen) > 1
    field.deleteLater()


# ---- scenario generator dialog -----------------------------------------------------

@pytest.fixture()
def lib(db_conn):
    return ScenarioLibraryRepository(db_conn)


def _wait_worker(dialog, timeout_ms=4000):
    from PySide6.QtTest import QTest
    elapsed = 0
    while getattr(dialog, "_generating", False) and elapsed < timeout_ms:
        QTest.qWait(50)
        elapsed += 50


def test_scenario_dialog_builds_config_and_previews(qapp, lib):
    provider = MockProvider([_GOOD_SCENARIO])
    dialog = ScenarioGeneratorDialog(lambda: provider, None, lib)
    dialog.field("genre").combo.setCurrentText("Horror")
    dialog.field("story_scale").combo.setCurrentText("Cosmic")
    config = dialog.build_config()
    assert config.genre == "Horror" and config.story_scale == "Cosmic"
    dialog._generate()
    _wait_worker(dialog)
    assert "Fog Harbour" in dialog.preview.toPlainText()
    dialog.deleteLater()
    QThreadPool.globalInstance().waitForDone(8000)


def test_scenario_dialog_randomize_respects_locks(qapp, lib):
    dialog = ScenarioGeneratorDialog(None, None, lib)
    dialog.field("genre").combo.setCurrentText("Fantasy")
    dialog.field("genre").lock_check.setChecked(True)
    for _ in range(10):
        dialog.randomize_unlocked()
        assert dialog.field("genre").value() == "Fantasy"
    dialog.deleteLater()


def test_scenario_dialog_save_and_load_roundtrip(qapp, lib):
    dialog = ScenarioGeneratorDialog(None, None, lib)
    dialog._last_scenario = PRESETS[0]
    dialog.field("genre").combo.setCurrentText("Mystery")
    monkey_name = "My pick"
    import kairpg.interface.dialogs.scenario_generator as sg
    old = QInputDialog.getText
    QInputDialog.getText = staticmethod(lambda *a, **k: (monkey_name, True))
    try:
        dialog._save()
    finally:
        QInputDialog.getText = old
    rows = lib.list()
    assert rows and rows[0]["name"] == monkey_name

    other = ScenarioGeneratorDialog(None, None, lib)
    QInputDialog.getItem = staticmethod(lambda *a, **k: (monkey_name, True))
    try:
        other._load_saved()
    finally:
        pass
    assert other.field("genre").value() == "Mystery"
    assert "Ashfall" in other.preview.toPlainText()
    dialog.deleteLater()
    other.deleteLater()


# ---- world generator dialog -------------------------------------------------------------

def test_world_dialog_config_includes_races(qapp):
    dialog = WorldGeneratorDialog(None, None)
    dialog.field("tech_level").combo.setCurrentText("Medieval")
    dialog.race_preset.setCurrentText("Custom…")     # opens the grid
    assert not dialog.races_detail.isHidden()
    dialog.race_boxes["Elves"].setChecked(True)      # individual choice
    dialog.race_boxes["Wild Animals"].setChecked(True)  # generic group
    assert "creatures" not in [f.key for f in
                               dialog.findChildren(ConfigField)
                               if f.key == "creatures"]
    dialog.custom_race_name.setText("Mosskin")
    dialog._add_custom_race()
    config = dialog.build_config()
    assert config.tech_level == "Medieval"
    assert "Elves" in config.races and "Wild Animals" in config.races
    assert "Dwarves" not in config.races  # no longer all-or-nothing tiers
    assert config.custom_races[0].name == "Mosskin"
    dialog.deleteLater()


def test_world_dialog_saves_generated_world(qapp, db_conn, monkeypatch):
    from kairpg.storage.repositories import WorldRepository
    worlds = WorldService(WorldRepository(db_conn))
    dialog = WorldGeneratorDialog(worlds, None)

    class FakeGenerated:
        name = "Testworld"
        genre = "fantasy"
        tone = "bright"
        description = "A test."
        entries = [
            {"kind": "location", "name": "Hill", "summary": "High.",
             "details": "Very high."},
        ]

    dialog._last_generated = FakeGenerated()
    QInputDialog.getText = staticmethod(lambda *a, **k: ("Testworld", True))
    dialog._save_world()
    saved = worlds.list()
    assert [w.name for w in saved] == ["Testworld"]
    assert len(worlds.list_entries(saved[0].id)) == 1
    dialog.deleteLater()


# ---- wizard + hub + window wiring -----------------------------------------------------------

def test_wizard_loads_saved_scenario(qapp, lib):
    from kairpg.interface.dialogs.new_campaign import NewCampaignWizard
    lib.add("Keeper", scenario_config_to_json(ScenarioConfig()),
            scenario_to_json(PRESETS[0]))
    wizard = NewCampaignWizard(provider_factory=None, library=lib)
    QInputDialog.getItem = staticmethod(lambda *a, **k: ("Keeper", True))
    wizard._load_saved_scenario()
    assert wizard.scenario_list.count() == len(PRESETS) + 2
    assert wizard.scenario_list.currentRow() == len(PRESETS)
    assert wizard.selected_scenario().title == "Ashfall"
    # cast page seeded from the scenario
    names = [wizard.cast_table.item(i, 0).text()
             for i in range(wizard.cast_table.rowCount())]
    assert "Maren Voss" in names
    wizard.deleteLater()


# ---- management dialogs -------------------------------------------------------------

def test_scenario_manager_delete_and_edit_in_place(qapp, lib):
    from kairpg.interface.dialogs.managers import ScenarioManagerDialog
    from PySide6.QtWidgets import QMessageBox as MB
    row = lib.add("Keeper", scenario_config_to_json(ScenarioConfig()), "")
    manager = ScenarioManagerDialog(None, None, lib)
    assert [manager.list.item(i).text() for i in range(manager.list.count())] \
        == ["Keeper"]

    # edit-in-place: generator built with the row saves over it, no dupes
    from kairpg.interface.dialogs.scenario_generator import ScenarioGeneratorDialog
    gen = ScenarioGeneratorDialog(None, None, lib, library_row=row)
    assert gen.windowTitle() == "Edit Scenario"
    gen.field("genre").combo.setCurrentText("Fantasy")
    QInputDialog.getText = staticmethod(lambda *a, **k: ("Keeper", True))
    gen._save()
    gen.deleteLater()
    rows = lib.list()
    assert len(rows) == 1
    assert json.loads(rows[0]["config"])["genre"] == "Fantasy"

    manager._reload()
    manager.list.setCurrentRow(0)
    MB.question = staticmethod(lambda *a, **k: MB.StandardButton.Yes)
    manager._delete()
    assert lib.list() == []
    manager.deleteLater()


def test_world_manager_lists_and_deletes(qapp, db_conn):
    from kairpg.interface.dialogs.managers import WorldManagerDialog
    from PySide6.QtWidgets import QMessageBox as MB
    from kairpg.storage.repositories import WorldRepository
    worlds = WorldService(WorldRepository(db_conn))
    a = worlds.create("Alpha")
    worlds.create("Beta")
    manager = WorldManagerDialog(worlds, None)
    names = [manager.list.item(i).text() for i in range(manager.list.count())]
    assert names == ["Alpha", "Beta"]
    manager.list.setCurrentRow(0)
    MB.question = staticmethod(lambda *a, **k: MB.StandardButton.Yes)
    manager._delete()
    assert [w.name for w in worlds.list()] == ["Beta"]
    assert worlds.get  # untouched service
    manager.deleteLater()
    del a


# ---- salvage + fallback ------------------------------------------------------------

def test_salvage_json_repairs_truncated_object():
    from kairpg.engines.scenario import salvage_json
    broken = '{"name": "Verdant", "entries": [{"kind": "location", "name": "Hill'
    fixed = json.loads(salvage_json(broken))
    assert fixed["name"] == "Verdant"
    assert fixed["entries"][0]["kind"] == "location"


def test_salvage_drops_dangling_key():
    from kairpg.engines.scenario import salvage_json
    broken = '{"a": 1, "b": "text", "c"'
    fixed = json.loads(salvage_json(broken))
    assert fixed == {"a": 1, "b": "text"}


def test_worldgen_falls_back_then_salvages_truncated_reply():
    truncated = _GOOD_WORLD[:-40]  # cut mid-entries, unbalanced
    provider = MockProvider(["", truncated])
    world = generate_world(provider, WorldConfig())
    assert world.name == "Verdant Collapse"
    assert provider.calls[1]["response_format"] is None


def test_generation_config_parses(tmp_path):
    from kairpg.config import load_config
    cfg = tmp_path / "c.toml"
    cfg.write_text('[generation]\nworld_max_tokens = 7000\n'
                   'scenario_max_tokens = 4000\n')
    loaded = load_config(cfg)
    assert loaded.generation.world_max_tokens == 7000
    assert loaded.generation.scenario_max_tokens == 4000


# ---- collision guard -----------------------------------------------------------------

def test_scenario_world_bound_disables_era_fields(qapp):
    from kairpg.storage.repositories import WorldRepository
    import sqlite3, tempfile, pathlib
    from kairpg.storage.db import open_database
    from kairpg.engines.world.service import WorldService as WS
    conn = open_database(pathlib.Path(tempfile.mkdtemp()) / "w.db")
    worlds = WS(WorldRepository(conn))
    worlds.create("Emberhold")
    dialog = ScenarioGeneratorDialog(None, worlds, None)
    dialog.field("time_period").combo.setCurrentText("Futuristic")
    dialog.field("supernatural").combo.setCurrentText("Dominant")
    dialog.world_combo.setCurrentText("Emberhold")
    assert not dialog.field("time_period").combo.isEnabled()
    assert not dialog.field("supernatural").combo.isEnabled()
    config = dialog.build_config()
    assert config.time_period is None and config.supernatural is None
    assert config.world_name == "Emberhold"
    dialog.world_combo.setCurrentIndex(0)
    assert dialog.field("time_period").combo.isEnabled()
    dialog.deleteLater()


def test_races_flat_roster_covers_genres(qapp):
    from kairpg.engines.worldgen import RACES
    for race in ("Elves",           # fantasy
                 "Vampires",        # horror
                 "Androids",        # science fiction
                 "Merfolk",         # aquatic
                 "Skinwalkers"):    # folklore
        assert race in RACES
    dialog = WorldGeneratorDialog(None)
    # no tier headings anywhere in the section — plain checkboxes only
    labels = [w.text() for w in dialog.findChildren(QLabel)]
    assert not [t for t in labels if t in ("Common:", "Uncommon:",
                                           "Rare:", "Mythical:")]
    dialog.race_preset.setCurrentText("Custom…")
    dialog.race_boxes["Androids"].setChecked(True)
    config = dialog.build_config()
    assert "Androids" in config.races
    dialog.deleteLater()


def test_race_preset_dropdown(qapp):
    dialog = WorldGeneratorDialog(None)
    assert dialog.races_detail.isHidden()          # presets by default
    dialog.race_preset.setCurrentText("Science Fiction")
    assert dialog.races_detail.isHidden()
    config = dialog.build_config()
    assert "Androids" in config.races and "Elves" not in config.races
    dialog.race_preset.setCurrentText("Humans only")
    assert dialog.build_config().races == ("Domesticated Animals",
                                           "Wild Animals")
    dialog.race_preset.setCurrentText("— AI decides —")
    assert dialog.build_config().races == ()
    dialog.race_preset.setCurrentText("Custom…")
    assert not dialog.races_detail.isHidden()
    dialog.deleteLater()



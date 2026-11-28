"""Phase 11: autonomous state changes, Edit Campaign, one-shot undo."""
import json

import pytest

from kairpg.ai.provider import MockProvider
from kairpg.config import MechanicsConfig
from kairpg.core.campaigns import CampaignService
from kairpg.core.story import ConversationService
from kairpg.core.undo import UndoError, UndoService
from kairpg.engines.character.service import CharacterService
from kairpg.engines.mechanics.changes import StateChangeService
from kairpg.engines.mechanics.service import MechanicsService
from kairpg.engines.mechanics.suggest import StateChangeSuggester
from kairpg.engines.memory.service import MemoryService
from kairpg.engines.world.service import WorldService
from kairpg.interface.dialogs.edit_campaign import EditCampaignDialog
from kairpg.interface.main_window import MainWindow
from kairpg.storage.repositories import (
    CampaignRepository,
    CharacterRepository,
    ConversationRepository,
    MechanicsRepository,
    MemoryRepository,
    WorldRepository,
)


@pytest.fixture()
def ctx(db_conn):
    campaigns = CampaignService(CampaignRepository(db_conn))
    characters = CharacterService(CharacterRepository(db_conn))
    mechanics = MechanicsService(MechanicsRepository(db_conn))

    def resolve_character(campaign_id, name):
        for c in CharacterService(CharacterRepository(db_conn)).cast_for(campaign_id):
            if c.name.lower() == name.lower():
                return c.id
        return None

    changes = StateChangeService(MechanicsRepository(db_conn), mechanics,
                                 resolve_character)
    conversations = ConversationService(ConversationRepository(db_conn))
    memories = MemoryService(MemoryRepository(db_conn))
    undo = UndoService(db_conn)
    return dict(db_conn=db_conn, campaigns=campaigns, characters=characters,
                mechanics=mechanics, changes=changes, conversations=conversations,
                memories=memories, undo=undo)


def _campaign_with_cast(ctx, name="Nightfall"):
    campaign = ctx["campaigns"].create(name, style="rpg")
    hero = ctx["characters"].create("Vex", "player")
    ctx["characters"].add_to_campaign(campaign.id, hero.id)
    return campaign, hero


# ---- auto state changes ---------------------------------------------------------

def _reply(*changes):
    return json.dumps({"changes": list(changes)})


def test_suggest_and_apply_applies_new_rows_only(ctx):
    campaign, hero = _campaign_with_cast(ctx)
    ctx["mechanics"].set_stat(hero.id, "agility", 10)
    provider = MockProvider([_reply(
        {"op": "stat_delta", "target": "Vex", "key": "agility", "amount": 2})])
    suggester = StateChangeSuggester(provider, ctx["changes"])
    applied = suggester.suggest_and_apply(
        campaign.id, [{"role": "assistant", "content": "You train hard."}], ["Vex"])
    assert len(applied) == 1
    assert ctx["mechanics"].stats(hero.id)["agility"] == 12
    assert ctx["changes"].pending(campaign.id) == []  # applied, not queued


def test_suggest_and_apply_leaves_manual_pending_alone(ctx):
    from kairpg.engines.mechanics.changes import Change
    campaign, hero = _campaign_with_cast(ctx)
    ctx["changes"].propose(campaign.id, Change(
        op="stat_set", target="Vex", key="might", amount=7), source="manual")
    provider = MockProvider([_reply(
        {"op": "stat_delta", "target": "Vex", "key": "agility", "amount": 1})])
    applied = StateChangeSuggester(provider, ctx["changes"]).suggest_and_apply(
        campaign.id, [{"role": "assistant", "content": "hi"}], ["Vex"])
    assert len(applied) == 1
    pending = ctx["changes"].pending(campaign.id)
    assert len(pending) == 1 and pending[0]["source"] == "manual"


def test_suggest_and_apply_skips_invalid_application(ctx):
    campaign, _hero = _campaign_with_cast(ctx)
    # change names a target that does not exist -> validation rejects at apply
    provider = MockProvider([_reply(
        {"op": "stat_set", "target": "Nobody", "key": "might", "amount": 5})])
    applied = StateChangeSuggester(provider, ctx["changes"]).suggest_and_apply(
        campaign.id, [{"role": "assistant", "content": "hi"}], ["Vex"])
    assert applied == []  # skipped, no crash; row stays pending for review


def test_mechanics_config_parses_auto_apply(tmp_path):
    from kairpg.config import ConfigError, load_config
    cfg = tmp_path / "c.toml"
    cfg.write_text('[strata]\n[mechanics]\nauto_apply = false\n')
    loaded = load_config(cfg)
    assert loaded.mechanics.auto_apply is False
    assert MechanicsConfig().auto_apply is True


# ---- undo ------------------------------------------------------------------------

def test_undo_reverts_messages_memories_dice_stats_items(ctx):
    campaign, hero = _campaign_with_cast(ctx)
    conv = ctx["conversations"].ensure_for_campaign(campaign.id)
    ctx["conversations"].commit_turn(conv.id, "t0", "before", "noted", "rpg")
    ctx["mechanics"].set_stat(hero.id, "agility", 10)
    ctx["mechanics"].add_item(campaign.id, "lantern", character_id=hero.id)
    ctx["undo"].capture(campaign.id)

    # the "last action": a turn, a memory, a stat bump, a new item, a roll
    ctx["conversations"].commit_turn(conv.id, "t1", "climb the wall",
                                     "You slip.", "rpg")
    ctx["memories"].add(campaign.id, "Vex slipped climbing.", status="accepted")
    ctx["mechanics"].adjust_stat(hero.id, "agility", -3)
    ctx["mechanics"].add_item(campaign.id, "rope", character_id=hero.id)
    lantern = ctx["mechanics"].find_item(campaign.id, "lantern",
                                         character_id=hero.id)
    ctx["mechanics"].change_quantity(lantern["id"], -1)  # deleted at 0
    from kairpg.engines.mechanics.service import DiceService
    import random
    DiceService(MechanicsRepository(ctx["db_conn"])).roll(
        campaign.id, "1d4", reason="slip", rng=random.Random(3))

    counts = ctx["undo"].revert(campaign.id)
    assert counts["messages"] == 2
    assert counts["memories"] == 1
    assert counts["dice"] == 1
    assert ctx["mechanics"].stats(hero.id)["agility"] == 10
    assert ctx["mechanics"].find_item(campaign.id, "lantern",
                                      character_id=hero.id) is not None
    assert ctx["mechanics"].find_item(campaign.id, "rope",
                                      character_id=hero.id) is None
    history = ctx["conversations"].history(conv.id)
    assert [m["content"] for m in history] == ["before", "noted"]


def test_undo_is_one_shot(ctx):
    campaign, _hero = _campaign_with_cast(ctx)
    ctx["undo"].capture(campaign.id)
    ctx["undo"].revert(campaign.id)
    with pytest.raises(UndoError):
        ctx["undo"].revert(campaign.id)  # cannot undo in succession


def test_undo_capture_replaces_previous(ctx):
    campaign, hero = _campaign_with_cast(ctx)
    ctx["mechanics"].set_stat(hero.id, "might", 5)
    ctx["undo"].capture(campaign.id)
    ctx["mechanics"].adjust_stat(hero.id, "might", 4)  # now 9
    ctx["undo"].capture(campaign.id)                    # snapshot moves forward
    ctx["mechanics"].adjust_stat(hero.id, "might", 4)  # now 13
    ctx["undo"].revert(campaign.id)
    assert ctx["mechanics"].stats(hero.id)["might"] == 9  # not 5


def test_undo_without_snapshot_raises(ctx):
    campaign, _hero = _campaign_with_cast(ctx)
    assert not ctx["undo"].has_snapshot(campaign.id)
    with pytest.raises(UndoError):
        ctx["undo"].revert(campaign.id)


def test_undo_drops_stats_added_since_snapshot(ctx):
    campaign, hero = _campaign_with_cast(ctx)
    ctx["undo"].capture(campaign.id)
    ctx["mechanics"].set_stat(hero.id, "luck", 3)
    ctx["undo"].revert(campaign.id)
    assert "luck" not in ctx["mechanics"].stats(hero.id)


# ---- edit campaign dialog -------------------------------------------------------------

def test_edit_campaign_dialog_saves_name_desc_world(qapp, ctx):
    campaign, _hero = _campaign_with_cast(ctx)
    worlds = WorldService(WorldRepository(ctx["db_conn"]))
    world = worlds.create("Emberhold", genre="dark fantasy")
    dialog = EditCampaignDialog(ctx["campaigns"], worlds, campaign.id)
    dialog.name_input.setText("Nightfall Chronicles")
    dialog.description_input.setPlainText("A new premise.")
    dialog.world_combo.setCurrentIndex(dialog.world_combo.findData(world.id))
    assert dialog._save() is None or dialog.result() in (0, 1)
    updated = ctx["campaigns"].get(campaign.id)
    assert updated.name == "Nightfall Chronicles"
    assert updated.description == "A new premise."
    assert updated.world_id == world.id
    dialog.deleteLater()


def test_edit_campaign_dialog_blocks_empty_name(qapp, ctx, monkeypatch):
    campaign, _hero = _campaign_with_cast(ctx)
    from PySide6.QtWidgets import QMessageBox
    monkeypatch.setattr(QMessageBox, "warning",
                        staticmethod(lambda *a, **k: None))
    dialog = EditCampaignDialog(ctx["campaigns"], None, campaign.id)
    dialog.name_input.setText("   ")
    dialog._save()
    assert dialog.result() != 1
    assert ctx["campaigns"].get(campaign.id).name == "Nightfall"
    dialog.deleteLater()


# ---- window wiring -----------------------------------------------------------------------

@pytest.fixture()
def undo_window(qapp, db_conn, config, ctx):
    provider = MockProvider(["The bell tolls.", "You look around. Nothing."])
    window = MainWindow(
        ctx["campaigns"], config,
        story_factory=lambda: __import__(
            "kairpg.core.story", fromlist=["StoryService"]
        ).StoryService(provider, ctx["conversations"]),
        conversations=ctx["conversations"],
        characters=ctx["characters"],
        memories=ctx["memories"],
        provider_factory=lambda: provider,
        worlds=WorldService(WorldRepository(db_conn)),
        changes=ctx["changes"],
        undo=ctx["undo"],
        connection=db_conn,
    )
    yield window, ctx, provider
    if window._sim_timer is not None:
        window._sim_timer.stop()
    from PySide6.QtCore import QThreadPool
    QThreadPool.globalInstance().waitForDone(8000)
    window.deleteLater()


def test_turn_captures_snapshot_and_enables_undo(undo_window):
    window, ctx, provider = undo_window
    campaign = ctx["campaigns"].create("Nightfall")
    window.refresh_campaigns(select_id=campaign.id)
    window.open_campaign(campaign.id)  # opening turn: no snapshot yet
    from PySide6.QtTest import QTest
    for _ in range(100):
        QTest.qWait(50)
        if not window.story._generating:
            break
    assert not ctx["undo"].has_snapshot(campaign.id)  # openings are not "your action"
    window.story.input.setPlainText("I examine the room.")
    window.story.send_message()
    assert ctx["undo"].has_snapshot(campaign.id)
    for _ in range(200):
        QTest.qWait(50)
        if not window.story._generating and not window._extract_running:
            break
    assert window.story.undo_button.isEnabled()


def test_undo_button_reverts_and_disables(undo_window, monkeypatch):
    window, ctx, provider = undo_window
    from PySide6.QtWidgets import QMessageBox
    monkeypatch.setattr(QMessageBox, "question",
                        staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes))
    monkeypatch.setattr(
        QMessageBox, "information",
        staticmethod(lambda *a, **k: (_ for _ in ()).throw(
            AssertionError("unexpected information dialog"))))
    campaign = ctx["campaigns"].create("Nightfall")
    window.refresh_campaigns(select_id=campaign.id)
    window.story.input.setPlainText("I examine the room.")
    window.story.send_message()
    from PySide6.QtTest import QTest
    for _ in range(200):
        QTest.qWait(50)
        # undo must wait for background maintenance, so wait for it too
        if not window.story._generating and not window._extract_running:
            break
    window.undo_last_action()
    conv = ctx["conversations"].ensure_for_campaign(campaign.id)
    assert ctx["conversations"].history(conv.id) == []
    assert not window.story.undo_button.isEnabled()

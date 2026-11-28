"""Phase 9 polish: menus/shortcuts, badges, dice log popup, geometry, scroll."""
import random

import pytest

from PySide6.QtCore import QSettings, Qt
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import QInputDialog, QMenu, QMessageBox

from kairpg.core.campaigns import CampaignService
from kairpg.core.story import ConversationService
from kairpg.engines.mechanics.service import DiceService, MechanicsService
from kairpg.engines.memory.service import MemoryService
from kairpg.engines.simulation.service import SimulationService
from kairpg.interface.main_window import MainWindow
from kairpg.interface.story_pane import StoryPane
from kairpg.storage.repositories import (
    CampaignRepository,
    ConversationRepository,
    MechanicsRepository,
    MemoryRepository,
    SimRepository,
)


@pytest.fixture()
def qsettings_tmp(tmp_path, monkeypatch):
    QSettings.setDefaultFormat(QSettings.Format.IniFormat)
    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope,
                      str(tmp_path))
    QSettings().clear()
    yield
    QSettings().clear()


@pytest.fixture()
def full_window(qapp, db_conn, config):
    service = CampaignService(CampaignRepository(db_conn))
    memories = MemoryService(MemoryRepository(db_conn))
    mrepo = MechanicsRepository(db_conn)
    sims = SimulationService(SimRepository(db_conn), memories, service)
    win = MainWindow(
        service, config,
        story_factory=lambda: None,
        conversations=ConversationService(ConversationRepository(db_conn)),
        memories=memories,
        changes=None,
        dice_service=DiceService(mrepo),
        sims=sims,
        connection=db_conn,
    )
    yield win, service, db_conn, memories, sims


def _menu_action(win, menu_title, action_text):
    for menu_action in win.menuBar().actions():
        if menu_action.text().replace("&", "") == menu_title:
            for action in menu_action.menu().actions():
                if action.text().replace("&", "").startswith(action_text):
                    return action
    raise AssertionError(f"action {action_text!r} not under {menu_title!r}")


# ---- menus and shortcuts ---------------------------------------------------------

def test_menus_and_shortcuts(qapp, full_window):
    win, *_ = full_window
    titles = [a.text().replace("&", "") for a in win.menuBar().actions()]
    assert titles == ["File", "View", "Help"]
    assert _menu_action(win, "File", "New campaign").shortcut() == QKeySequence("Ctrl+N")
    assert _menu_action(win, "File", "Quit").shortcut() == QKeySequence("Ctrl+Q")
    assert win.panel_toggle.shortcut() == QKeySequence("Ctrl+B")
    assert _menu_action(win, "Help", "About Kai-RPG").shortcut() == QKeySequence()
    # campaign-scoped actions moved into the compact popup menu
    campaign_actions = win.campaign_menu_button.menu().actions()
    by_text = {a.text(): a for a in campaign_actions if a.text()}
    assert by_text["Memories"].shortcut() == QKeySequence("Alt+M")
    assert by_text["World"].shortcut() == QKeySequence("Alt+O")
    assert by_text["Rules"].shortcut() == QKeySequence("Alt+R")
    assert by_text["Sim"].shortcut() == QKeySequence("Alt+S")
    assert by_text["Export…"].shortcut() == QKeySequence("Ctrl+E")
    assert by_text["Import…"].shortcut() == QKeySequence("Ctrl+I")


def test_campaign_actions_track_selection(qapp, full_window):
    win, service, *_ = full_window
    # nothing selected: campaign-scoped actions disabled, New/Import usable
    assert not win.rename_button.isEnabled()
    assert not win.export_button.isEnabled()
    assert win.new_button.isEnabled()
    assert win.import_button.isEnabled()

    campaign = service.create("Nightfall")
    win.refresh_campaigns(select_id=campaign.id)
    assert win.rename_button.isEnabled()
    assert win.export_button.isEnabled()

    win.campaign_list.setCurrentItem(None)
    assert not win.rules_button.isEnabled()


def test_panel_toggle_hides_sidebar(qapp, full_window):
    win, *_ = full_window
    win.show_play()
    assert win._left_panel.isVisibleTo(win)
    win.panel_toggle.setChecked(False)
    assert not win._left_panel.isVisibleTo(win)
    win.panel_toggle.setChecked(True)
    assert win._left_panel.isVisibleTo(win)


def test_about_action_shows_license_and_strata(qapp, full_window, monkeypatch):
    win, *_ = full_window
    shown = {}
    monkeypatch.setattr(QMessageBox, "about",
                        staticmethod(lambda parent, title, text: shown.update(
                            title=title, text=text)))
    _menu_action(win, "Help", "About").trigger()
    assert shown["title"] == "About Kai-RPG"
    assert "GPL-3.0" in shown["text"]
    assert "Niko1221/Strata" in shown["text"]


def test_new_campaign_shortcut_wired(qapp, full_window, monkeypatch):
    win, service, *_ = full_window
    monkeypatch.setattr(QInputDialog, "getText",
                        staticmethod(lambda *a, **k: ("", False)))
    _menu_action(win, "File", "New campaign").trigger()  # dialog cancelled
    assert service.list() == []


# ---- badges ------------------------------------------------------------------------

def test_pending_badges(qapp, full_window):
    win, service, _conn, memories, sims = full_window
    campaign = service.create("Nightfall")
    win.refresh_campaigns(select_id=campaign.id)

    assert win.memories_button.text() == "Memories"
    memories.add(campaign.id, "Pending thing.", status="pending")
    sim_row = SimRepository(_conn).add_event(campaign.id, 1, "Fog.", 2)
    win.refresh_badges()
    assert win.memories_button.text() == "Memories (1)"
    assert win.sim_button.text() == "Sim (1)"

    memories.resolve(memories.pending(campaign.id)[0].id, accept=True)
    sims.reject(sim_row["id"])
    win.refresh_badges()
    assert win.memories_button.text() == "Memories"
    assert win.sim_button.text() == "Sim"


def test_badges_clear_on_empty_selection(qapp, full_window):
    win, service, _conn, memories, _sims = full_window
    campaign = service.create("Nightfall")
    memories.add(campaign.id, "Pending.", status="pending")
    win.refresh_campaigns(select_id=campaign.id)
    assert win.memories_button.text() == "Memories (1)"
    win.campaign_list.setCurrentItem(None)
    assert win.memories_button.text() == "Memories"


# ---- dice log popup -----------------------------------------------------------------

def test_dice_log_menu_lists_rolls(qapp, full_window):
    _win, service, conn, _memories, _sims = full_window
    campaign = service.create("Nightfall")
    dice = DiceService(MechanicsRepository(conn))
    pane = StoryPane(lambda: None,
                     ConversationService(ConversationRepository(conn)),
                     dice_service=dice)
    pane.set_campaign(campaign.id)
    dice.roll(campaign.id, "1d2+3", reason="check", rng=random.Random(1))
    texts = [a.text() for a in pane.build_dice_history_menu().actions()]
    assert any("1d2+3" in t and "check" in t for t in texts)


def test_dice_log_menu_empty(qapp, full_window):
    _win, service, conn, _memories, _sims = full_window
    campaign = service.create("Nightfall")
    pane = StoryPane(lambda: None,
                     ConversationService(ConversationRepository(conn)),
                     dice_service=DiceService(MechanicsRepository(conn)))
    pane.set_campaign(campaign.id)
    texts = [a.text() for a in pane.build_dice_history_menu().actions()]
    assert texts == ["No rolls yet"]


# ---- history on selection + scroll ----------------------------------------------------

def test_selecting_campaign_shows_existing_history(qapp, db_conn, config):
    service = CampaignService(CampaignRepository(db_conn))
    conversations = ConversationService(ConversationRepository(db_conn))
    campaign = service.create("Nightfall")
    conv = conversations.ensure_for_campaign(campaign.id)
    conversations.commit_turn(conv.id, "t1", "open the door",
                              "The door creaks.", "novel")
    pane = StoryPane(lambda: None, conversations)
    pane.set_campaign(campaign.id)
    text = pane.view.toPlainText()
    assert "open the door" in text and "The door creaks." in text
    assert pane._at_bottom()


# ---- geometry persistence ---------------------------------------------------------------

def test_geometry_round_trip(qapp, full_window, qsettings_tmp):
    win, service, _conn, _memories, _sims = full_window
    win.resize(777, 555)
    win.close()
    assert QSettings().value("window/geometry") is not None

    win2 = MainWindow(service, win._config)
    win2._restore_geometry()
    assert win2.width() == 777 and win2.height() == 555


# ---- dark theme toggle ---------------------------------------------------------

def test_theme_toggle_switches_palette_and_persists(qapp, full_window,
                                                    qsettings_tmp):
    from PySide6.QtGui import QPalette
    from kairpg.interface.theme import SETTINGS_KEY

    win, *_ = full_window
    win.theme_toggle.setChecked(True)
    dark_window = qapp.palette().color(QPalette.ColorRole.Window)
    assert dark_window.lightness() < 128
    assert QSettings().value(SETTINGS_KEY) == "true"

    win.theme_toggle.setChecked(False)
    light_window = qapp.palette().color(QPalette.ColorRole.Window)
    assert light_window.lightness() > 128
    assert QSettings().value(SETTINGS_KEY) == "false"


def test_saved_choice_follows_system_without_setting(qapp, qsettings_tmp):
    from kairpg.interface.theme import saved_choice, system_prefers_dark
    assert saved_choice() == system_prefers_dark()

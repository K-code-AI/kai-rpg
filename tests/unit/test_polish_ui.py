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
    from kairpg.engines.character.service import CharacterService
    from kairpg.engines.world.service import WorldService
    from kairpg.storage.repositories import (
        CharacterRepository, ScenarioLibraryRepository, WorldRepository)
    win = MainWindow(
        service, config,
        characters=CharacterService(CharacterRepository(db_conn)),
        worlds=WorldService(WorldRepository(db_conn)),
        story_factory=lambda: None,
        conversations=ConversationService(ConversationRepository(db_conn)),
        memories=memories,
        changes=None,
        dice_service=DiceService(mrepo),
        sims=sims,
        connection=db_conn,
        scenario_library=ScenarioLibraryRepository(db_conn),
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
    # Extra is a PAGE now — no Extra menu in the menu bar
    assert titles == ["File", "View", "Help"]
    assert _menu_action(win, "File", "Generate a Start").shortcut() == QKeySequence("Ctrl+N")
    assert _menu_action(win, "File", "Load PNG").shortcut() == QKeySequence("Ctrl+L")
    assert _menu_action(win, "File", "Quit").shortcut() == QKeySequence("Ctrl+Q")
    # its shortcuts live on as window-level actions
    by_text = {a.text(): a.shortcut() for a in win.actions()}
    assert by_text["Edit Story"] == QKeySequence("Ctrl+G")
    assert by_text["Export Story"] == QKeySequence("Ctrl+E")
    assert by_text["Import Story"] == QKeySequence("Ctrl+I")
    assert by_text["Scenario Management"] == QKeySequence("Ctrl+Shift+S")
    assert by_text["World Management"] == QKeySequence("Ctrl+Shift+W")
    assert by_text["Settings"] == QKeySequence("Ctrl+Comma")
    assert win.panel_toggle.shortcut() == QKeySequence("Ctrl+B")
    assert _menu_action(win, "Help", "About Kai-RPG").shortcut() == QKeySequence()


def test_edit_hub_lists_every_section(qapp, full_window, monkeypatch):
    from kairpg.interface.dialogs.edit_hub import EditStoryDialog

    monkeypatch.setattr(QMessageBox, "warning",
                        staticmethod(lambda *a, **k: None))
    win, service, *_ = full_window
    campaign = service.create("Nightfall")
    seen = {}

    def fake_exec(dialog_self):
        seen["items"] = [dialog_self.list.item(i).text()
                         for i in range(dialog_self.list.count())]
        return 0

    monkeypatch.setattr(EditStoryDialog, "exec", fake_exec)
    win.open_edit_hub(campaign.id)
    labels = [t.split("   ")[0] for t in seen["items"]]
    assert labels == ["Story details…", "Cast…", "Memories…",
                      "World (select)…", "Rules…", "Simulation…",
                      "Export Story…", "Delete Story…"]


def test_panel_toggle_hides_sidebar(qapp, full_window):
    win, *_ = full_window
    win.show_play()
    assert win._cast_panel.isVisibleTo(win)
    win.panel_toggle.setChecked(False)
    assert not win._cast_panel.isVisibleTo(win)
    win.panel_toggle.setChecked(True)
    assert win._cast_panel.isVisibleTo(win)


def test_about_action_shows_license_and_ai_backends(qapp, full_window, monkeypatch):
    win, *_ = full_window
    shown = {}
    monkeypatch.setattr(QMessageBox, "about",
                        staticmethod(lambda parent, title, text: shown.update(
                            title=title, text=text)))
    _menu_action(win, "Help", "About").trigger()
    assert shown["title"] == "About Kai-RPG"
    assert "GPL-3.0" in shown["text"]
    assert "OpenAI" in shown["text"] and "Anthropic" in shown["text"]


def test_new_campaign_shortcut_wired(qapp, full_window, monkeypatch):
    win, service, *_ = full_window
    monkeypatch.setattr(QInputDialog, "getText",
                        staticmethod(lambda *a, **k: ("", False)))
    _menu_action(win, "File", "Generate a Start").trigger()  # dialog cancelled
    assert service.list() == []


# ---- badges ------------------------------------------------------------------------

def test_pending_badges(qapp, full_window):
    win, service, _conn, memories, sims = full_window
    campaign = service.create("Nightfall")
    win.refresh_campaigns(select_id=campaign.id)

    assert win._badge_counts["memories"] == 0
    memories.add(campaign.id, "Pending thing.", status="pending")
    sim_row = SimRepository(_conn).add_event(campaign.id, 1, "Fog.", 2)
    win.refresh_badges()
    assert win._badge_counts["memories"] == 1
    assert win._badge_counts["simulation"] == 1

    memories.resolve(memories.pending(campaign.id)[0].id, accept=True)
    sims.reject(sim_row["id"])
    win.refresh_badges()
    assert win._badge_counts["memories"] == 0
    assert win._badge_counts["simulation"] == 0


def test_badges_clear_on_empty_selection(qapp, full_window):
    win, service, _conn, memories, _sims = full_window
    campaign = service.create("Nightfall")
    memories.add(campaign.id, "Pending.", status="pending")
    win.refresh_campaigns(select_id=campaign.id)
    assert win._badge_counts["memories"] == 1
    win._select_story(None)
    assert win._badge_counts["memories"] == 0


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


# ---- story title + hub badges + journal view ------------------------------------

def test_story_title_shows_playing_story(qapp, full_window):
    win, service, *_ = full_window
    campaign = service.create("Nightfall", style="rpg")
    win._select_story(campaign.id)
    assert "Nightfall" in win.story_title.text()
    assert "rpg" in win.story_title.text()
    win._select_story(None)
    assert win.story_title.text() == "Story"


def test_hub_shows_waiting_counts(qapp, full_window, monkeypatch):
    from kairpg.interface.dialogs.edit_hub import EditStoryDialog
    monkeypatch.setattr(QMessageBox, "warning",
                        staticmethod(lambda *a, **k: None))
    win, service, _conn, memories, _sims = full_window
    campaign = service.create("Nightfall")
    memories.add(campaign.id, "Pending.", status="pending")
    win._select_story(campaign.id)
    seen = {}
    monkeypatch.setattr(EditStoryDialog, "exec", lambda d: seen.update(
        items=[d.list.item(i).text() for i in range(d.list.count())]) or 0)
    win.open_edit_hub(campaign.id)
    assert any("Memories…" in t and "1 waiting" in t for t in seen["items"])


def test_journal_view_is_read_only(qapp, full_window):
    from kairpg.engines.character.service import CharacterService
    from kairpg.interface.dialogs.character_editor import CharacterEditorDialog
    from kairpg.storage.repositories import CharacterRepository
    win, service, conn, *_ = full_window
    characters = CharacterService(CharacterRepository(conn))
    campaign = service.create("Nightfall")
    hero = characters.create("Vex", "player")
    characters.add_to_campaign(campaign.id, hero.id)
    win._select_story(campaign.id)
    win.refresh_cast()
    win.cast_list.setCurrentRow(0)
    assert win.cast_open_button.isEnabled()
    shown = []
    real_exec = CharacterEditorDialog.exec
    def spy(self):
        shown.append(self)
        return 0
    import kairpg.interface.main_window as mw
    # the pane calls dialog.exec(); patch the class used inside the window
    monkey_cls = CharacterEditorDialog
    monkey_cls.exec = spy
    try:
        win.open_character_entry()
    finally:
        monkey_cls.exec = real_exec
    assert shown and shown[0]._read_only
    assert not shown[0].name_edit.isEnabled()
    assert "Journal" in shown[0].windowTitle()
    shown[0].deleteLater()


def test_hub_world_select_assigns_existing_world(qapp, full_window, monkeypatch):
    from PySide6.QtWidgets import QInputDialog
    win, service, conn, _memories, _sims = full_window
    from kairpg.engines.world.service import WorldService
    from kairpg.storage.repositories import WorldRepository
    world = WorldService(WorldRepository(conn)).create("Emberhold")
    campaign = service.create("Nightfall")
    monkeypatch.setattr(
        QInputDialog, "getItem",
        staticmethod(lambda *a, **k: ("Emberhold", True)))
    win.select_world_for_story(campaign.id)
    assert service.get(campaign.id).world_id == world.id
    monkeypatch.setattr(
        QInputDialog, "getItem",
        staticmethod(lambda *a, **k: ("— no world —", True)))
    win.select_world_for_story(campaign.id)
    assert service.get(campaign.id).world_id is None


def test_saved_dark_theme_applies_at_startup(qapp, qsettings_tmp):
    """Regression: the saved choice used to be read BEFORE org/app names
    were set, so QSettings looked in the wrong file and the app always
    started light until you toggled twice."""
    from PySide6.QtGui import QPalette
    from kairpg.interface.theme import (SETTINGS_KEY, apply_saved_theme,
                                        saved_choice)
    QSettings().setValue(SETTINGS_KEY, "true")
    assert saved_choice() is True
    apply_saved_theme(qapp)
    assert qapp.palette().color(QPalette.ColorRole.Window).lightness() < 128
    QSettings().setValue(SETTINGS_KEY, "false")
    apply_saved_theme(qapp)
    assert qapp.palette().color(QPalette.ColorRole.Window).lightness() > 128


# ---- everything drawn in the main window, no pop-ups ------------------------------

def test_scenario_tools_are_pages_not_popups(qapp, full_window, monkeypatch):
    from kairpg.interface.dialogs.managers import ScenarioManagerDialog
    from kairpg.interface.dialogs.scenario_generator import \
        ScenarioGeneratorDialog
    from PySide6.QtWidgets import QDialog
    win, *_ = full_window
    opened = []
    monkeypatch.setattr(QDialog, "exec",
                        lambda self: opened.append("POPUP"))
    win.open_scenario_manager()
    assert isinstance(win._pages.currentWidget(), ScenarioManagerDialog)
    assert opened == []
    win._pages.currentWidget()._new()          # New… button
    assert isinstance(win._pages.currentWidget(), ScenarioGeneratorDialog)
    assert opened == []
    win._pages.currentWidget().on_back()       # ◀ Back
    assert isinstance(win._pages.currentWidget(), ScenarioManagerDialog)


def test_world_tools_are_pages_not_popups(qapp, full_window, monkeypatch):
    from kairpg.interface.dialogs.managers import WorldManagerDialog
    from kairpg.interface.dialogs.world_generator import WorldGeneratorDialog
    from kairpg.interface.dialogs.world_editor import WorldEditorDialog
    from PySide6.QtWidgets import QDialog
    win, *_ = full_window
    opened = []
    monkeypatch.setattr(QDialog, "exec",
                        lambda self: opened.append("POPUP"))
    win.open_world_manager()
    assert isinstance(win._pages.currentWidget(), WorldManagerDialog)
    win._pages.currentWidget()._new()
    assert isinstance(win._pages.currentWidget(), WorldGeneratorDialog)
    assert win._pages.currentWidget().race_preset.count() > 3
    win._pages.currentWidget().on_back()
    win._world_edit(win._worlds.create("Testworld"))
    assert isinstance(win._pages.currentWidget(), WorldEditorDialog)
    assert opened == []
    win._pages.currentWidget().on_back()

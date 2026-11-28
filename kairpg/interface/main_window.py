"""Main window: campaign management + story pane + cast roster + status.

Phase 2: the story pane streams generations (see story_pane.py). Phase 3 adds
the cast roster: characters per campaign, edited via CharacterEditorDialog.
All network work runs on QThreadPool workers; the window never blocks.
"""
from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, QSettings, Signal, Slot
from PySide6.QtWidgets import (
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..ai.discovery import DiscoveryError, StrataEndpoint, resolve
from ..ai.provider import Provider
from ..config import Config
from ..core.campaigns import Campaign, CampaignError, CampaignService
from ..core.story import ConversationService, StoryService
from ..engines.character.service import CharacterError, CharacterService
from ..engines.mechanics.changes import StateChangeService
from ..engines.memory.service import MemoryService
from ..engines.world.service import WorldService
from ..logging_setup import get_logger
from .dialogs.character_editor import CharacterEditorDialog
from .dialogs.memories import MemoriesDialog
from .dialogs.state_changes import StateChangeDialog
from .dialogs.world import WorldDialog
from .story_pane import StoryPane

_log = get_logger("interface.main_window")


def format_strata_status(endpoint: StrataEndpoint) -> str:
    context = f" · {endpoint.max_context // 1024}k ctx" if endpoint.max_context else ""
    return f"Strata: {endpoint.model_id}{context}"


class _StatusSignals(QObject):
    finished = Signal(bool, str)  # ok, message


class _StatusWorker(QRunnable):
    """Resolve the Strata endpoint off the UI thread."""

    def __init__(self, config: Config):
        super().__init__()
        self._config = config
        self.signals = _StatusSignals()
        self.setAutoDelete(True)

    @Slot()
    def run(self) -> None:  # pragma: no cover - exercised via MainWindow test wiring
        try:
            endpoint = resolve(self._config, timeout=3.0)
        except DiscoveryError as exc:
            _log.info("strata not available: %s", exc)
            self.signals.finished.emit(False, "Strata: offline")
        else:
            self.signals.finished.emit(True, format_strata_status(endpoint))


class MainWindow(QMainWindow):
    def __init__(
        self,
        service: CampaignService,
        config: Config,
        story_factory: Callable[[], StoryService] | None = None,
        conversations: ConversationService | None = None,
        characters: CharacterService | None = None,
        memories: MemoryService | None = None,
        provider_factory: Callable[[], Provider] | None = None,
        worlds: WorldService | None = None,
        changes: StateChangeService | None = None,
        dice_service=None,
        sims=None,                    # SimulationService
        runner_factory=None,          # Callable[[], TickRunner]
        turn_slot=None,               # shared TurnSlot for story-vs-tick politeness
        connection=None,              # sqlite3 connection for export/import
    ):
        super().__init__()
        self._service = service
        self._config = config
        self._characters = characters
        self._memories = memories
        self._provider_factory = provider_factory
        self._conversations = conversations
        self._worlds = worlds
        self._changes = changes
        self._dice_service = dice_service
        self._sims = sims
        self._runner_factory = runner_factory
        self._turn_slot = turn_slot
        self._connection = connection
        self._pool = QThreadPool.globalInstance()
        self.setWindowTitle("Kai-RPG")
        self.resize(1100, 700)
        self._build_ui(story_factory, conversations)
        self._build_menus()
        self._restore_geometry()
        self.refresh_campaigns()
        self._start_sim_timer()

    # ---- UI construction ------------------------------------------------

    def _build_ui(
        self,
        story_factory: Callable[[], StoryService] | None,
        conversations: ConversationService | None,
    ) -> None:
        central = QWidget(self)
        layout = QHBoxLayout(central)

        left = QVBoxLayout()
        left.addWidget(QLabel("Campaigns"))
        self.campaign_list = QListWidget()
        self.campaign_list.currentItemChanged.connect(self._on_selection_changed)
        left.addWidget(self.campaign_list, stretch=1)

        buttons = QHBoxLayout()
        self.new_button = QPushButton("New")
        self.new_button.clicked.connect(self.new_campaign)
        self.rename_button = QPushButton("Rename")
        self.rename_button.clicked.connect(self.rename_campaign)
        self.delete_button = QPushButton("Delete")
        self.delete_button.clicked.connect(self.delete_campaign)
        self.memories_button = QPushButton("Memories")
        self.memories_button.setToolTip("Review AI-suggested memories; manage canon")
        self.memories_button.clicked.connect(self.open_memories)
        self.world_button = QPushButton("World")
        self.world_button.setToolTip("Manage the authored world and its lore")
        self.world_button.clicked.connect(self.open_world)
        self.rules_button = QPushButton("Rules")
        self.rules_button.setToolTip("Review AI-suggested stat/inventory changes; dice log")
        self.rules_button.clicked.connect(self.open_rules)
        self.sim_button = QPushButton("Sim")
        self.sim_button.setToolTip("Story clock and off-world events (opt-in per campaign)")
        self.sim_button.clicked.connect(self.open_sim)
        self.export_button = QPushButton("Export")
        self.export_button.setToolTip("Save this campaign as a portable JSON file")
        self.export_button.clicked.connect(self.export_selected)
        self.import_button = QPushButton("Import")
        self.import_button.setToolTip("Create a new campaign from an exported file")
        self.import_button.clicked.connect(self.import_from_file)
        for button in (self.new_button, self.rename_button, self.delete_button,
                       self.memories_button, self.world_button, self.rules_button,
                       self.sim_button, self.export_button, self.import_button):
            buttons.addWidget(button)
        left.addLayout(buttons)

        left_panel = QWidget()
        left_panel.setLayout(left)
        left_panel.setFixedWidth(240)
        layout.addWidget(left_panel)

        if story_factory is not None and conversations is not None:
            self.story = StoryPane(
                story_factory, conversations, default_style=self._config.story.style,
                dice_service=self._dice_service, turn_slot=self._turn_slot,
            )
            layout.addWidget(self.story, stretch=1)
        else:
            self.story = None

        if self._characters is not None:
            right = QVBoxLayout()
            right.addWidget(QLabel("Cast"))
            self.cast_list = QListWidget()
            self.cast_list.itemDoubleClicked.connect(lambda _item: self.edit_character())
            right.addWidget(self.cast_list, stretch=1)

            cast_buttons = QHBoxLayout()
            self.cast_new_button = QPushButton("New")
            self.cast_new_button.clicked.connect(self.new_character)
            self.cast_add_button = QPushButton("Add")
            self.cast_add_button.setToolTip("Add an existing character to this campaign")
            self.cast_add_button.clicked.connect(self.add_existing_character)
            self.cast_edit_button = QPushButton("Edit")
            self.cast_edit_button.clicked.connect(self.edit_character)
            self.cast_remove_button = QPushButton("Remove")
            self.cast_remove_button.setToolTip("Remove from this campaign (keeps the character)")
            self.cast_remove_button.clicked.connect(self.remove_character_from_cast)
            for button in (self.cast_new_button, self.cast_add_button,
                           self.cast_edit_button, self.cast_remove_button):
                cast_buttons.addWidget(button)
            right.addLayout(cast_buttons)

            right_panel = QWidget()
            right_panel.setLayout(right)
            right_panel.setFixedWidth(220)
            layout.addWidget(right_panel)
        else:
            self.cast_list = None

        self.setCentralWidget(central)

        self.status_label = QLabel("Strata: checking…")
        self.statusBar().addPermanentWidget(self.status_label)
        self.refresh_status_button = QPushButton("Re-check Strata")
        self.refresh_status_button.clicked.connect(self.check_strata)
        self.statusBar().addPermanentWidget(self.refresh_status_button)

    # ---- campaign list ---------------------------------------------------

    def refresh_campaigns(self, select_id: int | None = None) -> None:
        self.campaign_list.clear()
        for campaign in self._service.list():
            item = QListWidgetItem(campaign.name)
            item.setData(Qt.ItemDataRole.UserRole, campaign.id)
            self.campaign_list.addItem(item)
            if select_id is not None and campaign.id == select_id:
                self.campaign_list.setCurrentItem(item)

    def selected_id(self) -> int | None:
        item = self.campaign_list.currentItem()
        return int(item.data(Qt.ItemDataRole.UserRole)) if item else None

    def _on_selection_changed(self, current: QListWidgetItem | None, _previous) -> None:
        campaign_id = None
        if current is not None:
            try:
                self._service.get(int(current.data(Qt.ItemDataRole.UserRole)))
                campaign_id = int(current.data(Qt.ItemDataRole.UserRole))
            except CampaignError:
                campaign_id = None
        if self.story is not None:
            self.story.set_campaign(campaign_id)
        self.refresh_cast()
        self.refresh_badges()

    # ---- menus, shortcuts, about, persistence --------------------------------

    def _build_menus(self) -> None:
        bar = self.menuBar()
        file_menu = bar.addMenu("&File")
        self._add_action(file_menu, "&New campaign", self.new_campaign, "Ctrl+N")
        file_menu.addSeparator()
        self._add_action(file_menu, "&Export campaign", self.export_selected, "Ctrl+E")
        self._add_action(file_menu, "&Import campaign", self.import_from_file, "Ctrl+I")
        file_menu.addSeparator()
        self._add_action(file_menu, "&Quit", self.close, "Ctrl+Q")

        view_menu = bar.addMenu("&View")
        self._add_action(view_menu, "Memories", self.open_memories, "Alt+M")
        self._add_action(view_menu, "&World", self.open_world, "Alt+O")
        self._add_action(view_menu, "&Rules", self.open_rules, "Alt+R")
        self._add_action(view_menu, "S&im", self.open_sim, "Alt+S")
        view_menu.addSeparator()
        self._add_action(view_menu, "Re-check Strata", self.check_strata, "F5")

        help_menu = bar.addMenu("&Help")
        self._add_action(help_menu, "&About Kai-RPG", self.show_about)

    def _add_action(self, menu, label: str, slot, shortcut: str | None = None) -> None:
        from PySide6.QtGui import QKeySequence

        action = menu.addAction(label)
        if shortcut:
            action.setShortcut(QKeySequence(shortcut))
            action.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
        action.triggered.connect(slot)

    def show_about(self) -> None:
        QMessageBox.about(
            self,
            "About Kai-RPG",
            "<b>Kai-RPG</b> — local-first interactive storytelling.<br><br>"
            "All story, character, memory, world and game state lives in a "
            "local SQLite database. The AI backend is the local "
            "<a href=\"https://github.com/Niko1221/Strata\">Strata</a> server; "
            "the model is yours to swap at any time.<br><br>"
            "The AI may only <i>suggest</i> — every memory, state change and "
            "world event becomes canon only after you approve it.<br><br>"
            "Licensed under the GNU GPL-3.0-or-later.",
        )

    def refresh_badges(self) -> None:
        """Show pending review counts right on the buttons that open the queues."""
        campaign_id = self.selected_id()
        specs = [
            (getattr(self, "memories_button", None),
             self._memories.pending(campaign_id) if self._memories and campaign_id else []),
            (getattr(self, "rules_button", None),
             self._changes.pending(campaign_id) if self._changes and campaign_id else []),
            (getattr(self, "sim_button", None),
             self._sims.pending(campaign_id) if self._sims and campaign_id else []),
        ]
        for button, pending in specs:
            if button is None:
                continue
            base = button.property("baseText") or button.text().split(" (")[0]
            button.setProperty("baseText", base)
            button.setText(f"{base} ({len(pending)})" if pending else base)

    def _restore_geometry(self) -> None:
        settings = QSettings()
        saved = settings.value("window/geometry")
        if saved is not None:
            try:
                self.restoreGeometry(saved)
            except (TypeError, ValueError):
                pass

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt naming
        QSettings().setValue("window/geometry", self.saveGeometry())
        super().closeEvent(event)

    # ---- cast roster --------------------------------------------------------

    def refresh_cast(self) -> None:
        if self.cast_list is None:
            return
        self.cast_list.clear()
        campaign_id = self.selected_id()
        if campaign_id is None or self._characters is None:
            return
        for character in self._characters.cast_for(campaign_id):
            item = QListWidgetItem(f"{character.name} ({character.role})")
            item.setData(Qt.ItemDataRole.UserRole, character.id)
            self.cast_list.addItem(item)

    def _selected_character_id(self) -> int | None:
        if self.cast_list is None:
            return None
        item = self.cast_list.currentItem()
        return int(item.data(Qt.ItemDataRole.UserRole)) if item else None

    def new_character(self) -> None:
        campaign_id = self.selected_id()
        if campaign_id is None:
            QMessageBox.information(self, "No campaign", "Select a campaign first.")
            return
        dialog = CharacterEditorDialog(self._characters, None, self)
        if dialog.exec() != CharacterEditorDialog.DialogCode.Accepted:
            return
        character_id = dialog.saved_character_id
        if character_id is not None:
            try:
                self._characters.add_to_campaign(campaign_id, character_id)
            except CharacterError as exc:
                QMessageBox.warning(self, "Cannot add to cast", str(exc))
        self.refresh_cast()

    def add_existing_character(self) -> None:
        campaign_id = self.selected_id()
        if campaign_id is None:
            QMessageBox.information(self, "No campaign", "Select a campaign first.")
            return
        cast_ids = {c.id for c in self._characters.cast_for(campaign_id)}
        candidates = [c for c in self._characters.list() if c.id not in cast_ids]
        if not candidates:
            QMessageBox.information(self, "No characters", "No other characters to add yet.")
            return
        label, accepted = QInputDialog.getItem(
            self, "Add character", "Character:",
            [f"{c.name} ({c.role})" for c in candidates], 0, False,
        )
        if not accepted:
            return
        chosen = candidates[[f"{c.name} ({c.role})" for c in candidates].index(label)]
        try:
            self._characters.add_to_campaign(campaign_id, chosen.id)
        except CharacterError as exc:
            QMessageBox.warning(self, "Cannot add to cast", str(exc))
            return
        self.refresh_cast()

    def edit_character(self) -> None:
        character_id = self._selected_character_id()
        if character_id is None:
            return
        try:
            character = self._characters.get(character_id)
        except CharacterError:
            return
        dialog = CharacterEditorDialog(self._characters, character, self)
        if dialog.exec() == CharacterEditorDialog.DialogCode.Accepted:
            self.refresh_cast()

    def remove_character_from_cast(self) -> None:
        campaign_id = self.selected_id()
        character_id = self._selected_character_id()
        if campaign_id is None or character_id is None:
            return
        try:
            self._characters.remove_from_campaign(campaign_id, character_id)
        except CharacterError as exc:
            QMessageBox.warning(self, "Cannot remove", str(exc))
            return
        self.refresh_cast()

    # ---- actions ----------------------------------------------------------

    def new_campaign(self) -> None:
        name, accepted = QInputDialog.getText(self, "New campaign", "Name:")
        if not accepted or not name.strip():
            return
        try:
            campaign = self._service.create(name)
        except CampaignError as exc:
            QMessageBox.warning(self, "Cannot create campaign", str(exc))
            return
        self.refresh_campaigns(select_id=campaign.id)

    def rename_campaign(self) -> None:
        campaign_id = self.selected_id()
        if campaign_id is None:
            return
        current = self._service.get(campaign_id)
        name, accepted = QInputDialog.getText(self, "Rename campaign", "Name:", text=current.name)
        if not accepted or not name.strip() or name.strip() == current.name:
            return
        try:
            self._service.rename(campaign_id, name)
        except CampaignError as exc:
            QMessageBox.warning(self, "Cannot rename campaign", str(exc))
            return
        self.refresh_campaigns(select_id=campaign_id)

    def delete_campaign(self) -> None:
        campaign_id = self.selected_id()
        if campaign_id is None:
            return
        current = self._service.get(campaign_id)
        answer = QMessageBox.question(
            self,
            "Delete campaign",
            f"Delete campaign {current.name!r}? This cannot be undone.",
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            self._service.delete(campaign_id)
        except CampaignError as exc:
            QMessageBox.warning(self, "Cannot delete campaign", str(exc))
            return
        self.refresh_campaigns()

    # ---- memories -------------------------------------------------------------

    def open_memories(self) -> None:
        campaign_id = self.selected_id()
        if campaign_id is None:
            QMessageBox.information(self, "No campaign", "Select a campaign first.")
            return
        if (self._memories is None or self._provider_factory is None
                or self._conversations is None or self._characters is None):
            QMessageBox.information(self, "Unavailable", "Memory system not wired up.")
            return
        dialog = MemoriesDialog(
            self._memories, self._characters, self._conversations,
            campaign_id, self._provider_factory,
            extract_turns=self._config.memory.extract_turns,
            extract_max_memories=self._config.memory.extract_max_memories,
            parent=self,
        )
        dialog.exec()

    # ---- world ------------------------------------------------------------------

    def open_world(self) -> None:
        campaign_id = self.selected_id()
        if campaign_id is None:
            QMessageBox.information(self, "No campaign", "Select a campaign first.")
            return
        if self._worlds is None:
            QMessageBox.information(self, "Unavailable", "World system not wired up.")
            return
        dialog = WorldDialog(self._worlds, self._service, campaign_id, parent=self)
        dialog.exec()

    # ---- rules / state changes ----------------------------------------------------

    def open_rules(self) -> None:
        campaign_id = self.selected_id()
        if campaign_id is None:
            QMessageBox.information(self, "No campaign", "Select a campaign first.")
            return
        if (self._changes is None or self._characters is None
                or self._conversations is None or self._provider_factory is None):
            QMessageBox.information(self, "Unavailable", "Rules system not wired up.")
            return
        dialog = StateChangeDialog(
            self._changes, self._characters, self._conversations,
            campaign_id, self._provider_factory, parent=self,
        )
        dialog.exec()
        self.refresh_badges()
        self.refresh_badges()

    # ---- simulation ---------------------------------------------------------------

    def open_sim(self) -> None:
        campaign_id = self.selected_id()
        if campaign_id is None:
            QMessageBox.information(self, "No campaign", "Select a campaign first.")
            return
        if (self._sims is None or self._runner_factory is None
                or self._memories is None):
            QMessageBox.information(self, "Unavailable", "Simulation not wired up.")
            return
        from .dialogs.simulation import SimulationDialog
        dialog = SimulationDialog(
            self._sims, self._service, self._memories,
            campaign_id, self._runner_factory,
            max_output_tokens=self._config.simulation.max_output_tokens,
            parent=self,
        )
        dialog.exec()
        self.refresh_badges()

    def _start_sim_timer(self) -> None:
        if self._sims is None or self._runner_factory is None:
            self._sim_timer = None
            return
        from PySide6.QtCore import QTimer
        self._sim_timer = QTimer(self)
        self._sim_timer.setInterval(
            max(5, self._config.simulation.check_seconds) * 1000
        )
        self._sim_timer.timeout.connect(self._maybe_auto_tick)
        self._sim_timer.start()

    def _maybe_auto_tick(self) -> None:
        """Fire one background tick only if a clock is due and the slot is free."""
        campaign_id = self.selected_id()
        if campaign_id is None:
            return
        from datetime import datetime, timezone
        from ...engines.simulation.engine import is_due
        clock = self._sims.get_clock_if_exists(campaign_id)
        if clock is None or not is_due(clock, datetime.now(timezone.utc)):
            return
        if self._turn_slot is not None and not self._turn_slot.try_acquire():
            return  # a story turn owns Strata right now; check again later
        from .dialogs.simulation import _TickWorker
        worker = _TickWorker(
            self._runner_factory, campaign_id,
            self._config.simulation.max_output_tokens,
            on_done=(self._turn_slot.release if self._turn_slot is not None else None),
        )
        worker.signals.finished.connect(self._on_auto_tick)
        self._pool.start(worker)

    @Slot(bool, str)
    def _on_auto_tick(self, ok: bool, message: str) -> None:
        self.statusBar().showMessage(message, 8000)
        self.refresh_badges()

    # ---- campaign file IO ----------------------------------------------------------

    def export_selected(self) -> None:
        campaign_id = self.selected_id()
        if campaign_id is None:
            QMessageBox.information(self, "No campaign", "Select a campaign first.")
            return
        if self._connection is None:
            QMessageBox.information(self, "Unavailable", "No database connection.")
            return
        from pathlib import Path

        from PySide6.QtWidgets import QFileDialog

        from ..core.portable import PortableError, export_campaign, write_document

        campaign = self._service.get(campaign_id)
        default = f"{campaign.name.replace(' ', '_')}.kairpg.json"
        file_name, _ = QFileDialog.getSaveFileName(
            self, "Export campaign", str(Path.home() / default),
            "JSON (*.json);;All files (*)",
        )
        if not file_name:
            return
        try:
            document = export_campaign(self._connection, campaign_id)
            path = write_document(document, Path(file_name))
        except PortableError as exc:
            QMessageBox.warning(self, "Export failed", str(exc))
            return
        self.statusBar().showMessage(f"Exported to {path.name}", 6000)

    def import_from_file(self) -> None:
        if self._connection is None:
            QMessageBox.information(self, "Unavailable", "No database connection.")
            return
        from pathlib import Path

        from PySide6.QtWidgets import QFileDialog

        from ..core.portable import (
            ImportCollision,
            PortableError,
            import_campaign,
            load_document,
        )
        from .dialogs.campaign_io import ImportPreviewDialog

        file_name, _ = QFileDialog.getOpenFileName(
            self, "Import campaign", str(Path.home()),
            "JSON (*.json);;All files (*)",
        )
        if not file_name:
            return
        try:
            document = load_document(Path(file_name))
        except PortableError as exc:
            QMessageBox.warning(self, "Cannot import", str(exc))
            return
        suggested = str(document.campaign.get("name", "Imported campaign"))
        preview = ImportPreviewDialog(document, suggested, parent=self)
        if not preview.exec():
            return
        try:
            summary = import_campaign(self._connection, document,
                                      new_name=preview.chosen_name())
        except (ImportCollision, PortableError) as exc:
            QMessageBox.warning(self, "Import failed", str(exc))
            return
        self.refresh_campaigns(select_id=summary["campaign_id"])
        self.refresh_badges()
        self.statusBar().showMessage(
            f"Imported {summary['name']}: {summary['messages']} messages, "
            f"{summary['memories']} memories", 8000)

    # ---- strata status -----------------------------------------------------

    def check_strata(self) -> None:
        self.status_label.setText("Strata: checking…")
        worker = _StatusWorker(self._config)
        worker.signals.finished.connect(self._on_status)
        self._pool.start(worker)

    @Slot(bool, str)
    def _on_status(self, ok: bool, message: str) -> None:
        self.status_label.setText(message)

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
    QMenu,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)
from PySide6.QtGui import QKeySequence

from ..ai.discovery import DiscoveryError, StrataEndpoint, resolve
from ..ai.provider import Provider
from ..config import Config
from ..core.campaigns import Campaign, CampaignError, CampaignService
from ..core.creator import CampaignCreator
from ..core.undo import UndoError, UndoService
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
from .theme import saved_choice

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


class _ExtractSignals(QObject):
    done = Signal(int, int, int)  # memories stored, auto-accepted, changes applied


class _ExtractWorker(QRunnable):
    """Background memory maintenance after a story turn. Skips politely when
    the Strata slot is busy (the next turn will try again)."""

    def __init__(self, provider_factory, memories, conversations, characters,
                 campaign_id, extract_turns, max_memories, auto_accept,
                 turn_slot=None, changes=None, auto_apply_changes=False):
        super().__init__()
        self._provider_factory = provider_factory
        self._memories = memories
        self._conversations = conversations
        self._characters = characters
        self._campaign_id = campaign_id
        self._extract_turns = extract_turns
        self._max_memories = max_memories
        self._auto_accept = auto_accept
        self._turn_slot = turn_slot
        self._changes = changes
        self._auto_apply_changes = auto_apply_changes
        self.signals = _ExtractSignals()
        self.setAutoDelete(True)

    @Slot()
    def run(self) -> None:
        if self._turn_slot is not None and not self._turn_slot.try_acquire():
            self.signals.done.emit(0, 0)
            return
        try:
            from ..engines.memory.extraction import MemoryExtractor

            conversation = self._conversations.ensure_for_campaign(self._campaign_id)
            history = self._conversations.history(conversation.id)
            if not history:
                self.signals.done.emit(0, 0, 0)
                return
            cast = self._characters.cast_for(self._campaign_id) if self._characters else []
            extractor = MemoryExtractor(self._provider_factory(), self._memories)
            stored = extractor.extract(
                self._campaign_id, history[-2 * self._extract_turns:], cast,
                max_memories=self._max_memories)
            accepted = 0
            if self._auto_accept:
                for memory in stored:
                    try:
                        self._memories.resolve(memory.id, accept=True)
                        accepted += 1
                    except Exception:
                        _log.debug("auto-accept skipped memory %s", memory.id,
                                   exc_info=True)
            applied = 0
            if self._changes is not None and self._auto_apply_changes:
                from ..engines.mechanics.suggest import StateChangeSuggester
                try:
                    suggester = StateChangeSuggester(
                        self._provider_factory(), self._changes)
                    applied = len(suggester.suggest_and_apply(
                        self._campaign_id,
                        history[-2 * self._extract_turns:],
                        [c.name for c in cast]))
                except Exception as exc:
                    _log.info("auto state changes skipped: %s", exc)
            self.signals.done.emit(len(stored), accepted, applied)
        except Exception as exc:
            _log.info("auto memory extraction skipped: %s", exc)
            self.signals.done.emit(0, 0, 0)
        finally:
            if self._turn_slot is not None:
                self._turn_slot.release()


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
        creator: CampaignCreator | None = None,
        undo: UndoService | None = None,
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
        self._creator = creator
        self._undo = undo
        self._extract_running = False
        self._pool = QThreadPool.globalInstance()
        self.setWindowTitle("Kai-RPG")
        self.resize(1100, 700)
        self._pages = QStackedWidget()
        self._build_home_page()
        self._build_ui(story_factory, conversations)
        self.setCentralWidget(self._pages)
        self._build_menus()
        self._restore_geometry()
        self.refresh_campaigns()
        self._update_campaign_actions(self.selected_id())
        self._start_sim_timer()
        self.show_home()

    # ---- home screen ------------------------------------------------------

    def _build_home_page(self) -> None:
        page = QWidget()
        box = QVBoxLayout(page)
        box.addStretch(2)
        title = QLabel("Kai-RPG")
        title.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        title.setStyleSheet("font-size:32px; font-weight:bold;")
        box.addWidget(title)
        subtitle = QLabel("Local-first interactive storytelling — your story, "
                          "your machine, your model.")
        subtitle.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        subtitle.setStyleSheet("color:#9fb4cc;")
        box.addWidget(subtitle)
        box.addSpacing(28)

        buttons = QVBoxLayout()
        buttons.setSpacing(10)
        for label, slot, tip in (
            ("New Campaign", self.new_campaign,
             "Pick a style, a starting world, and let the AI open the story"),
            ("Load Campaign", self.load_campaign,
             "Continue an existing campaign"),
            ("Import Campaign", self.import_from_file,
             "Bring in a campaign from an exported file"),
            ("Export Campaign", self.export_from_home,
             "Save a campaign to a portable JSON file"),
            ("Quit", self.close, "Leave Kai-RPG"),
        ):
            button = QPushButton(label)
            button.setMinimumHeight(44)
            button.setMinimumWidth(280)
            button.clicked.connect(slot)
            if tip:
                button.setToolTip(tip)
            buttons.addWidget(button)
        holder = QHBoxLayout()
        holder.addStretch(1)
        inner = QVBoxLayout()
        inner.addLayout(buttons)
        holder.addLayout(inner)
        holder.addStretch(1)
        box.addLayout(holder)
        box.addStretch(3)
        self.home_new_button = buttons.itemAt(0).widget()
        self._pages.addWidget(page)

    def show_home(self) -> None:
        self._pages.setCurrentIndex(0)

    def show_play(self) -> None:
        self._pages.setCurrentIndex(1)

    def load_campaign(self) -> None:
        campaigns = self._service.list()
        if not campaigns:
            QMessageBox.information(self, "No campaigns",
                                    "There is nothing to load yet — start a new campaign.")
            self.new_campaign()
            return
        labels = [c.name for c in campaigns]
        label, accepted = QInputDialog.getItem(
            self, "Load campaign", "Campaign:", labels, 0, False)
        if not accepted:
            return
        campaign = campaigns[labels.index(label)]
        self.open_campaign(campaign.id)

    def export_from_home(self) -> None:
        campaigns = self._service.list()
        if not campaigns:
            QMessageBox.information(self, "No campaigns", "Nothing to export yet.")
            return
        labels = [c.name for c in campaigns]
        label, accepted = QInputDialog.getItem(
            self, "Export campaign", "Which campaign?", labels, 0, False)
        if not accepted:
            return
        self._export_campaign(campaigns[labels.index(label)].id)

    def open_campaign(self, campaign_id: int) -> None:
        """Enter the play view with this campaign selected; a fresh campaign
        gets the AI's opening turn."""
        self.show_play()
        for i in range(self.campaign_list.count()):
            if self.campaign_list.item(i).data(Qt.ItemDataRole.UserRole) == campaign_id:
                self.campaign_list.setCurrentItem(self.campaign_list.item(i))
                break
        if self.story is not None:
            campaign = self._service.get(campaign_id)
            self.story.set_style(campaign.style)
            self.story.set_campaign(campaign_id, hook=campaign.description)
            self.story.maybe_open()

    # ---- UI construction ------------------------------------------------

    def _build_ui(
        self,
        story_factory: Callable[[], StoryService] | None,
        conversations: ConversationService | None,
    ) -> None:
        central = QWidget(self)
        layout = QHBoxLayout(central)

        left = QVBoxLayout()
        header = QHBoxLayout()
        self.home_button = QPushButton("Home")
        self.home_button.setToolTip("Back to the main screen")
        self.home_button.clicked.connect(self.show_home)
        header.addWidget(self.home_button)
        header.addWidget(QLabel("Campaigns"), stretch=1)
        left.addLayout(header)
        self.campaign_list = QListWidget()
        self.campaign_list.currentItemChanged.connect(self._on_selection_changed)
        left.addWidget(self.campaign_list, stretch=1)

        actions_row = QHBoxLayout()
        self.new_button = QPushButton("New")
        self.new_button.clicked.connect(self.new_campaign)
        actions_row.addWidget(self.new_button)
        actions_row.addStretch(1)

        # Everything that acts on the selected campaign lives in one compact
        # popup menu — the cramped nine-button row truncated every label and
        # half of them were inert without a selection anyway.
        self.campaign_menu_button = QToolButton()
        self.campaign_menu_button.setText("⋯")
        self.campaign_menu_button.setToolTip("Campaign actions")
        self.campaign_menu_button.setPopupMode(
            QToolButton.ToolButtonPopupMode.InstantPopup)
        campaign_menu = QMenu(self.campaign_menu_button)
        self.edit_button = self._add_action(
            campaign_menu, "Edit campaign…", self.edit_campaign, None,
            "Change name, premise or world (style stays locked)")
        self.rename_button = self._add_action(campaign_menu, "Rename…",
                                              self.rename_campaign)
        self.delete_button = self._add_action(campaign_menu, "Delete…",
                                              self.delete_campaign)
        campaign_menu.addSeparator()
        self.memories_button = self._add_action(
            campaign_menu, "Memories", self.open_memories, "Alt+M",
            "Review AI-suggested memories; manage canon")
        self.world_button = self._add_action(
            campaign_menu, "World", self.open_world, "Alt+O",
            "Manage the authored world and its lore")
        self.rules_button = self._add_action(
            campaign_menu, "Rules", self.open_rules, "Alt+R",
            "Review AI-suggested stat/inventory changes; dice log")
        self.sim_button = self._add_action(
            campaign_menu, "Sim", self.open_sim, "Alt+S",
            "Story clock and off-world events (opt-in per campaign)")
        campaign_menu.addSeparator()
        self.export_button = self._add_action(
            campaign_menu, "Export…", self.export_selected, "Ctrl+E",
            "Save this campaign as a portable JSON file")
        self.import_button = self._add_action(
            campaign_menu, "Import…", self.import_from_file, "Ctrl+I",
            "Create a new campaign from an exported file")
        self.campaign_menu_button.setMenu(campaign_menu)
        actions_row.addWidget(self.campaign_menu_button)
        left.addLayout(actions_row)

        left_panel = QWidget()
        left_panel.setLayout(left)
        left_panel.setFixedWidth(240)
        self._left_panel = left_panel
        layout.addWidget(left_panel)

        if story_factory is not None and conversations is not None:
            self.story = StoryPane(
                story_factory, conversations, default_style=self._config.story.style,
                dice_service=self._dice_service, turn_slot=self._turn_slot,
                provider_factory=self._provider_factory,
                suggestions_enabled=self._config.story.suggestions,
            )
            self.story.on_turn_committed = self._on_story_committed
            self.story.on_turn_started = self._on_turn_started
            self.story.undo_button.clicked.connect(self.undo_last_action)
            layout.addWidget(self.story, stretch=1)
        else:
            self.story = None

        if self._characters is not None:
            right = QVBoxLayout()
            self.cast_header = QLabel("Cast")
            right.addWidget(self.cast_header)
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

        self._pages.addWidget(central)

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
            hook = ""
            if campaign_id is not None:
                try:
                    campaign = self._service.get(campaign_id)
                    hook = campaign.description
                    self.story.set_style(campaign.style)
                except CampaignError:
                    campaign_id = None
            self.story.set_campaign(campaign_id, hook=hook)
        self.refresh_cast()
        self.refresh_badges()
        self._update_campaign_actions(campaign_id)
        self._refresh_undo()

    def _update_campaign_actions(self, campaign_id: int | None) -> None:
        """Campaign-scoped actions are only meaningful with a selection."""
        for name in ("edit_button", "rename_button", "delete_button",
                     "memories_button",
                     "world_button", "rules_button", "sim_button",
                     "export_button"):
            action = getattr(self, name, None)
            if action is not None:
                action.setEnabled(campaign_id is not None)

    # ---- menus, shortcuts, about, persistence --------------------------------

    def _build_menus(self) -> None:
        bar = self.menuBar()
        file_menu = bar.addMenu("&File")
        self._add_action(file_menu, "&New campaign", self.new_campaign, "Ctrl+N")
        self._add_action(file_menu, "&Open campaign…", self.load_campaign, "Ctrl+O")
        file_menu.addSeparator()
        self._add_action(file_menu, "&Home", self.show_home, "Ctrl+H")
        file_menu.addSeparator()
        self._add_action(file_menu, "&Export campaign", self.export_selected)
        self._add_action(file_menu, "&Import campaign", self.import_from_file)
        file_menu.addSeparator()
        self._add_action(file_menu, "&Quit", self.close, "Ctrl+Q")

        view_menu = bar.addMenu("&View")
        self.panel_toggle = view_menu.addAction("Campaign &Panel")
        self.panel_toggle.setCheckable(True)
        self.panel_toggle.setChecked(True)
        self.panel_toggle.setShortcut(QKeySequence("Ctrl+B"))
        self.panel_toggle.toggled.connect(
            lambda on: self._left_panel.setVisible(on))
        self.theme_toggle = view_menu.addAction("Dark Theme")
        self.theme_toggle.setCheckable(True)
        self.theme_toggle.setChecked(saved_choice())
        self.theme_toggle.toggled.connect(self._on_theme_toggle)
        view_menu.addSeparator()
        self._add_action(view_menu, "Re-check Strata", self.check_strata, "F5")

        help_menu = bar.addMenu("&Help")
        self._add_action(help_menu, "&About Kai-RPG", self.show_about)

    def _on_theme_toggle(self, dark: bool) -> None:
        from PySide6.QtWidgets import QApplication
        from .theme import apply_theme
        apply_theme(QApplication.instance(), dark)

    def _add_action(self, menu, label: str, slot, shortcut: str | None = None,
                    tooltip: str | None = None):
        action = menu.addAction(label)
        if shortcut:
            action.setShortcut(QKeySequence(shortcut))
            action.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
        if tooltip:
            action.setToolTip(tooltip)
            action.setStatusTip(tooltip)
        action.triggered.connect(slot)
        return action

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
        # Once the story has begun the cast is a journal: no adding or
        # removing people mid-campaign — new faces arrive through play.
        started = bool(
            campaign_id is not None and self._conversations is not None
            and self._conversations.has_messages(campaign_id))
        for name in ("cast_new_button", "cast_add_button", "cast_remove_button"):
            button = getattr(self, name, None)
            if button is not None:
                button.setEnabled(not started)
                button.setToolTip(
                    "The cast is locked once the story begins" if started else "")
        self.cast_header.setText("Cast & journal" if started else "Cast")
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
        try:
            accepted = dialog.exec() == CharacterEditorDialog.DialogCode.Accepted
            character_id = dialog.saved_character_id if accepted else None
        finally:
            dialog.deleteLater()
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
        try:
            accepted = dialog.exec() == CharacterEditorDialog.DialogCode.Accepted
        finally:
            dialog.deleteLater()
        if accepted:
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
        if self._creator is None:  # minimal wiring (tests, offline shells)
            name, accepted = QInputDialog.getText(self, "New campaign", "Name:")
            if not accepted or not name.strip():
                return
            try:
                campaign = self._service.create(name)
            except CampaignError as exc:
                QMessageBox.warning(self, "Cannot create campaign", str(exc))
                return
            self.refresh_campaigns(select_id=campaign.id)
            return
        from .dialogs.new_campaign import NewCampaignWizard
        wizard = NewCampaignWizard(self, provider_factory=self._provider_factory)
        try:
            accepted = wizard.exec() == NewCampaignWizard.DialogCode.Accepted
            result = wizard.collect() if accepted else None
        finally:
            # deleteLater is the supported destruction path; letting the last
            # Python reference drop raw can crash shiboken at GC time.
            wizard.deleteLater()
        if result is None:
            return
        if not result.name:
            return
        try:
            campaign = self._creator.create(result.name, result.style,
                                            result.scenario, result.cast)
        except CampaignError as exc:
            QMessageBox.warning(self, "Cannot create campaign", str(exc))
            return
        self.refresh_campaigns(select_id=campaign.id)
        self.open_campaign(campaign.id)

    def edit_campaign(self) -> None:
        campaign_id = self.selected_id()
        if campaign_id is None:
            return
        from .dialogs.edit_campaign import EditCampaignDialog
        dialog = EditCampaignDialog(self._service, self._worlds, campaign_id,
                                    parent=self)
        try:
            accepted = dialog.exec() == EditCampaignDialog.DialogCode.Accepted
        finally:
            dialog.deleteLater()
        if not accepted:
            return
        campaign = self._service.get(campaign_id)
        self.refresh_campaigns(select_id=campaign_id)
        if self.story is not None:
            self.story.set_campaign(campaign_id, hook=campaign.description)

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
        try:
            dialog.exec()
        finally:
            dialog.deleteLater()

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
        try:
            dialog.exec()
        finally:
            dialog.deleteLater()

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
        try:
            dialog.exec()
        finally:
            dialog.deleteLater()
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
        try:
            dialog.exec()
        finally:
            dialog.deleteLater()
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
        self._export_campaign(campaign_id)

    def _export_campaign(self, campaign_id: int) -> None:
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
        try:
            accepted = bool(preview.exec())
            chosen = preview.chosen_name() if accepted else ""
        finally:
            preview.deleteLater()
        if not accepted:
            return
        try:
            summary = import_campaign(self._connection, document,
                                      new_name=chosen)
        except (ImportCollision, PortableError) as exc:
            QMessageBox.warning(self, "Import failed", str(exc))
            return
        self.refresh_campaigns(select_id=summary["campaign_id"])
        self.refresh_badges()
        self.statusBar().showMessage(
            f"Imported {summary['name']}: {summary['messages']} messages, "
            f"{summary['memories']} memories", 8000)

    # ---- undo ------------------------------------------------------------------

    def _on_turn_started(self) -> None:
        if self._undo is None:
            return
        campaign_id = self.selected_id()
        if campaign_id is not None:
            try:
                self._undo.capture(campaign_id)
            except Exception:
                _log.exception("undo snapshot failed")

    def _refresh_undo(self) -> None:
        if self.story is None:
            return
        campaign_id = self.selected_id()
        self.story.undo_button.setEnabled(
            self._undo is not None
            and campaign_id is not None
            and not self._extract_running
            and self._undo.has_snapshot(campaign_id))

    def undo_last_action(self) -> None:
        campaign_id = self.selected_id()
        if campaign_id is None or self._undo is None:
            return
        if self._extract_running:
            QMessageBox.information(
                self, "Just a moment",
                "Memory maintenance is still running — try undo again in a second.")
            return
        answer = QMessageBox.question(
            self, "Undo last action",
            "Revert your last action completely? This deletes the last "
            "exchange and everything it changed — stats, items, memories "
            "and rolls. This cannot be undone itself.",
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            counts = self._undo.revert(campaign_id)
        except UndoError as exc:
            QMessageBox.information(self, "Nothing to undo", str(exc))
            return
        if self.story is not None:
            self.story.reload_history(scroll_to_end=True)
        self.refresh_cast()
        self.refresh_badges()
        self._refresh_undo()
        self.statusBar().showMessage(
            f"Undone: {counts['messages']} messages, {counts['memories']} memories, "
            f"{counts['stats']} stats, {counts['dice']} rolls", 8000)

    # ---- autonomous memory ---------------------------------------------------

    def _on_story_committed(self) -> None:
        """The player plays; memory maintenance happens by itself (config
        [memory] auto_extract/auto_accept). The Memories dialog stays the
        place to inspect, edit or delete what was stored."""
        mem_cfg = self._config.memory
        if not mem_cfg.auto_extract:
            return
        campaign_id = self.selected_id()
        if campaign_id is None or self._memories is None \
                or self._provider_factory is None or self._conversations is None:
            return
        if self._extract_running:
            return
        self._extract_running = True
        self._refresh_undo()  # undo waits while maintenance runs
        worker = _ExtractWorker(
            self._provider_factory, self._memories, self._conversations,
            self._characters, campaign_id,
            extract_turns=mem_cfg.extract_turns,
            max_memories=mem_cfg.extract_max_memories,
            auto_accept=mem_cfg.auto_accept,
            turn_slot=self._turn_slot,
            changes=self._changes,
            auto_apply_changes=self._config.mechanics.auto_apply,
        )
        worker.signals.done.connect(self._on_extraction_done)
        self._pool.start(worker)

    @Slot(int, int, int)
    def _on_extraction_done(self, stored: int, accepted: int,
                            applied: int) -> None:
        self._extract_running = False
        parts = []
        if stored:
            parts.append(f"Memory: {stored} new"
                         + (f" ({accepted} stored)" if accepted else ""))
        if applied:
            parts.append(f"{applied} state change(s) applied")
        if parts:
            self.refresh_badges()
            self.statusBar().showMessage(" · ".join(parts), 8000)
        self._refresh_undo()

    # ---- strata status -----------------------------------------------------

    def check_strata(self) -> None:
        self.status_label.setText("Strata: checking…")
        worker = _StatusWorker(self._config)
        worker.signals.finished.connect(self._on_status)
        self._pool.start(worker)

    @Slot(bool, str)
    def _on_status(self, ok: bool, message: str) -> None:
        self.status_label.setText(message)

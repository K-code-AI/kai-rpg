"""Main window: campaign management + story pane + cast roster + status.

Phase 2: the story pane streams generations (see story_pane.py). Phase 3 adds
the cast roster: characters per campaign, edited via CharacterEditorDialog.
All network work runs on QThreadPool workers; the window never blocks.
"""
from __future__ import annotations

import base64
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
from PySide6.QtGui import QAction, QKeySequence, QIcon, QPixmap

from ..ai.connection import AIConnection, AIConnectionError, resolve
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
from .scroll import scrollable
from .story_pane import StoryPane
from .theme import saved_choice

_log = get_logger("interface.main_window")


def _portrait_icon(portrait_b64: str) -> QIcon | None:
    """Cast-list icon from a character's stored portrait (None if none)."""
    if not portrait_b64:
        return None
    pixmap = QPixmap()
    if not pixmap.loadFromData(base64.b64decode(portrait_b64)):
        return None
    return QIcon(pixmap.scaled(32, 32, Qt.KeepAspectRatio, Qt.SmoothTransformation))


def format_ai_status(connection: AIConnection) -> str:
    context = f" · {connection.max_context // 1024}k ctx" if connection.max_context else ""
    return f"AI: {connection.model}{context}"


class _StatusSignals(QObject):
    finished = Signal(bool, str)  # ok, message


class _StatusWorker(QRunnable):
    """Resolve the AI connection off the UI thread."""

    def __init__(self, config: Config):
        super().__init__()
        self._config = config
        self.signals = _StatusSignals()
        self.setAutoDelete(True)

    @Slot()
    def run(self) -> None:  # pragma: no cover - exercised via MainWindow test wiring
        try:
            connection = resolve(self._config, timeout=3.0)
        except AIConnectionError as exc:
            _log.info("ai not available: %s", exc)
            self.signals.finished.emit(False, "AI: offline")
        else:
            self.signals.finished.emit(True, format_ai_status(connection))


class _ExtractSignals(QObject):
    done = Signal(int, int, int)  # memories stored, auto-accepted, changes applied


class _ExtractWorker(QRunnable):
    """Background memory maintenance after a story turn. Skips politely when
    the AI slot is busy (the next turn will try again)."""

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
        scenario_library=None,          # ScenarioLibraryRepository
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
        self._scenario_library = scenario_library
        self._extract_running = False
        self._current_id: int | None = None
        self._pool = QThreadPool.globalInstance()
        self.setWindowTitle("Kai-RPG")
        self.resize(1100, 700)
        from .story_style import StoryStyle
        self._reading_style = StoryStyle.load()
        self._pages = QStackedWidget()
        self._build_home_page()
        self._build_extra_page()
        self._build_ui(story_factory, conversations)
        self._build_settings_page()
        self.setCentralWidget(self._pages)
        self._build_menus()
        self._restore_geometry()
        self.refresh_campaigns()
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
            ("Load PNG…", self.load_png_start,
             "Import a character card PNG — chat with them, or play an "
             "adventure around them"),
            ("Generate a Start", self.new_campaign,
             "No PNG? Pick a style and a starting world, and let the AI "
             "open the story"),
            ("Load Story", self.load_campaign,
             "Continue an existing story"),
            ("Extra", self.show_extra,
             "Scenario & world management, edit story, import and export"),
            ("Settings", self.show_settings,
             "Fonts, colours, spacing, alignment, scaling, reading behaviour"),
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
        self.home_extra_button = buttons.itemAt(3).widget()
        self._pages.addWidget(scrollable(page))

    def show_home(self) -> None:
        self._pages.setCurrentIndex(0)

    def show_play(self) -> None:
        self._pages.setCurrentIndex(2)

    def show_extra(self) -> None:
        self._pages.setCurrentIndex(1)

    def show_settings(self) -> None:
        self.settings_page.load_from(self._reading_style)
        self._pages.setCurrentIndex(3)

    def _build_settings_page(self) -> None:
        from .settings_page import SettingsPage
        self.settings_page = SettingsPage(on_save=self._apply_reading_style)
        self.settings_page._on_back = self.show_home
        self._pages.addWidget(self.settings_page)

    def _apply_reading_style(self, style) -> None:
        from PySide6.QtWidgets import QApplication
        self._reading_style = style
        app = QApplication.instance()
        base = app.property("kairpg_base_font")
        style.apply_to_app(app, base_font=base)
        if self.story is not None:
            self.story.set_reading_style(style)
        self.statusBar().showMessage("Settings saved", 3000)

    def _build_extra_page(self) -> None:
        """Extra is a page, not a dropdown: management tools and story
        import/export, with a way back."""
        page = QWidget()
        box = QVBoxLayout(page)
        box.addStretch(1)
        title = QLabel("Extra")
        title.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        title.setStyleSheet("font-size:26px; font-weight:bold;")
        box.addWidget(title)
        box.addSpacing(20)
        buttons = QVBoxLayout()
        buttons.setSpacing(10)
        for label, slot, tip in (
            ("Scenario Management", self.open_scenario_manager,
             "Create, edit and delete saved scenarios"),
            ("World Management", self.open_world_manager,
             "Create, edit and delete saved worlds"),
            ("Edit Story", self.edit_from_home,
             "Edit every part of an ongoing story — nothing is locked, "
             "so read the disclaimer first"),
            ("Import Story", self.import_from_file,
             "Bring in a story from an exported file"),
            ("Export Story", self.export_from_home,
             "Save a story to a portable JSON file"),
        ):
            button = QPushButton(label)
            button.setMinimumHeight(44)
            button.setMinimumWidth(280)
            button.clicked.connect(slot)
            if tip:
                button.setToolTip(tip)
            buttons.addWidget(button)
        back = QPushButton("◀ Back")
        back.setMinimumHeight(36)
        back.setMinimumWidth(280)
        back.clicked.connect(self.show_home)
        buttons.addSpacing(12)
        buttons.addWidget(back)
        holder = QHBoxLayout()
        holder.addStretch(1)
        inner = QVBoxLayout()
        inner.addLayout(buttons)
        holder.addLayout(inner)
        holder.addStretch(1)
        box.addLayout(holder)
        box.addStretch(2)
        self.home_extra_back_button = back
        self._pages.addWidget(scrollable(page))

    def _pick_story(self, title: str, prompt: str) -> int | None:
        """Pick a story by name; defaults to the story being played."""
        stories = self._service.list()
        if not stories:
            return None
        labels = [c.name for c in stories]
        start = 0
        if self._current_id is not None:
            ids = [c.id for c in stories]
            if self._current_id in ids:
                start = ids.index(self._current_id)
        label, accepted = QInputDialog.getItem(self, title, prompt, labels,
                                               start, False)
        if not accepted:
            return None
        return stories[labels.index(label)].id

    def load_campaign(self) -> None:
        if not self._service.list():
            QMessageBox.information(self, "No stories yet",
                                    "There is nothing to load yet — start a new story.")
            self.new_campaign()
            return
        campaign_id = self._pick_story("Load story", "Story:")
        if campaign_id is not None:
            self.open_campaign(campaign_id)

    def edit_from_home(self) -> None:
        campaign_id = self._pick_story("Edit story", "Which story?")
        if campaign_id is not None:
            self.open_edit_hub(campaign_id)

    def export_from_home(self) -> None:
        if not self._service.list():
            QMessageBox.information(self, "No stories yet", "Nothing to export yet.")
            return
        campaign_id = self._pick_story("Export story", "Which story?")
        if campaign_id is not None:
            self._export_campaign(campaign_id)

    def open_campaign(self, campaign_id: int) -> None:
        """Enter the play view with this story; a fresh one gets the AI's
        opening turn."""
        self.show_play()
        self._select_story(campaign_id)
        if self.story is not None:
            self.story.maybe_open()

    # ---- UI construction ------------------------------------------------

    def _build_ui(
        self,
        story_factory: Callable[[], StoryService] | None,
        conversations: ConversationService | None,
    ) -> None:
        central = QWidget(self)
        layout = QHBoxLayout(central)

        # The play view is deliberately bare: a slim top bar, the story and
        # the journal. Every editor lives behind Edit Story, off the home
        # screen (or File > Edit Story) — playing should feel like playing.
        center_col = QVBoxLayout()
        top_bar = QHBoxLayout()
        self.home_button = QPushButton("◀ Home")
        self.home_button.setToolTip("Back to the main screen")
        self.home_button.clicked.connect(self.show_home)
        top_bar.addWidget(self.home_button)
        self.story_title = QLabel("Story")
        font = self.story_title.font()
        font.setBold(True)
        self.story_title.setFont(font)
        top_bar.addWidget(self.story_title, stretch=1)
        center_col.addLayout(top_bar)

        if story_factory is not None and conversations is not None:
            self.story = StoryPane(
                story_factory, conversations, default_style=self._config.story.style,
                dice_service=self._dice_service, turn_slot=self._turn_slot,
                provider_factory=self._provider_factory,
                suggestions_enabled=self._config.story.suggestions,
                style=self._reading_style,
            )
            self.story.on_turn_committed = self._on_story_committed
            self.story.on_turn_started = self._on_turn_started
            self.story.undo_button.clicked.connect(self.undo_last_action)
            center_col.addWidget(self.story, stretch=1)
        else:
            self.story = None

        if self._characters is not None:
            right = QVBoxLayout()
            self.cast_header = QLabel("Cast & Journal")
            right.addWidget(self.cast_header)
            self.cast_list = QListWidget()
            self.cast_list.currentItemChanged.connect(
                lambda *_: self._refresh_cast_open_button())
            self.cast_list.itemDoubleClicked.connect(
                lambda _item: self.open_character_entry())
            right.addWidget(self.cast_list, stretch=1)
            # One button while playing: read the entry. Editing the cast is
            # an Edit Story job, not a play-time one.
            self.cast_open_button = QPushButton("Open")
            self.cast_open_button.setToolTip("Read this cast member's entry")
            self.cast_open_button.setEnabled(False)
            self.cast_open_button.clicked.connect(self.open_character_entry)
            right.addWidget(self.cast_open_button)

            right_panel = QWidget()
            right_panel.setLayout(right)
            right_panel.setFixedWidth(220)
            self._cast_panel = right_panel
            layout.addWidget(right_panel)
        else:
            self.cast_list = None
            self._cast_panel = None

        center_col_widget = QWidget()
        center_col_widget.setLayout(center_col)
        layout.insertWidget(0, center_col_widget, stretch=1)
        self._pages.addWidget(central)

        self.status_label = QLabel("AI: checking…")
        self.statusBar().addPermanentWidget(self.status_label)
        self.refresh_status_button = QPushButton("Re-check AI")
        self.refresh_status_button.clicked.connect(self.check_ai)
        self.statusBar().addPermanentWidget(self.refresh_status_button)

    # ---- story selection ---------------------------------------------------

    def refresh_campaigns(self, select_id: int | None = None) -> None:
        """Keep the playing story valid and refresh its title. The old
        campaign list is gone — the home screen is the navigator."""
        if select_id is not None:
            self._select_story(select_id)
            return
        if self._current_id is not None:
            try:
                self._service.get(self._current_id)
            except CampaignError:
                self._select_story(None)
        self._update_story_title()

    def selected_id(self) -> int | None:
        return self._current_id

    def _select_story(self, campaign_id: int | None) -> None:
        if campaign_id is not None:
            try:
                campaign = self._service.get(campaign_id)
            except CampaignError:
                campaign_id = None
        self._current_id = campaign_id
        if self.story is not None:
            hook = ""
            if campaign_id is not None:
                hook = campaign.description
                self.story.set_style(campaign.style)
            self.story.set_campaign(campaign_id, hook=hook)
        self._update_story_title()
        self.refresh_cast()
        self.refresh_badges()
        self._refresh_undo()

    def _update_story_title(self) -> None:
        if self._current_id is None:
            self.story_title.setText("Story")
            return
        try:
            campaign = self._service.get(self._current_id)
        except CampaignError:
            self.story_title.setText("Story")
            return
        self.story_title.setText(f"{campaign.name} — {campaign.style}")

    # ---- menus, shortcuts, about, persistence --------------------------------

    def _build_menus(self) -> None:
        bar = self.menuBar()
        file_menu = bar.addMenu("&File")
        self._add_action(file_menu, "&Generate a Start", self.new_campaign, "Ctrl+N")
        self._add_action(file_menu, "&Load PNG…", self.load_png_start, "Ctrl+L")
        self._add_action(file_menu, "&Open Story\u2026", self.load_campaign, "Ctrl+O")
        file_menu.addSeparator()
        self._add_action(file_menu, "&Home", self.show_home, "Ctrl+H")
        file_menu.addSeparator()
        self._add_action(file_menu, "&Quit", self.close, "Ctrl+Q")

        view_menu = bar.addMenu("&View")
        self.panel_toggle = view_menu.addAction("&Cast Panel")
        self.panel_toggle.setCheckable(True)
        self.panel_toggle.setChecked(True)
        self.panel_toggle.setShortcut(QKeySequence("Ctrl+B"))
        self.panel_toggle.toggled.connect(
            lambda on: self._cast_panel is not None
            and self._cast_panel.setVisible(on))
        self.theme_toggle = view_menu.addAction("Dark Theme")
        self.theme_toggle.setCheckable(True)
        self.theme_toggle.setChecked(saved_choice())
        self.theme_toggle.toggled.connect(self._on_theme_toggle)
        view_menu.addSeparator()
        self._add_action(view_menu, "Re-check AI", self.check_ai, "F5")

        # Extra is a page, not a menu — its shortcuts stay alive as
        # window-level actions.
        for label, slot, shortcut in (
            ("Scenario Management", self.open_scenario_manager, "Ctrl+Shift+S"),
            ("World Management", self.open_world_manager, "Ctrl+Shift+W"),
            ("Edit Story", self.edit_from_home, "Ctrl+G"),
            ("Import Story", self.import_from_file, "Ctrl+I"),
            ("Export Story", self.export_from_home, "Ctrl+E"),
            ("Settings", self.show_settings, "Ctrl+Comma"),
        ):
            action = QAction(label, self)
            action.setShortcut(QKeySequence(shortcut))
            action.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
            action.triggered.connect(slot)
            self.addAction(action)

        help_menu = bar.addMenu("&Help")
        self._add_action(help_menu, "&About Kai-RPG", self.show_about)

    def _on_theme_toggle(self, dark: bool) -> None:
        from PySide6.QtWidgets import QApplication
        from .theme import apply_theme
        app = QApplication.instance()
        apply_theme(app, dark)
        # custom canvas colours sit on top of the theme
        self._reading_style.apply_to_app(
            app, base_font=app.property("kairpg_base_font"))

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
            "local SQLite database. The AI backend is any "
            "<b>OpenAI- or Anthropic-compatible endpoint</b> (OpenAI, "
            "Anthropic, Ollama, vLLM, a local server…) configured in "
            "config.toml; the model is yours to swap at any time.<br><br>"
            "The AI writes, remembers and applies changes as you play — and "
            "the <b>Undo</b> button rewinds your last action completely if it "
            "ever gets ahead of you. Everything editable lives behind "
            "<b>Edit Story</b>.<br><br>"
            "Licensed under the GNU GPL-3.0-or-later.",
        )

    def refresh_badges(self) -> None:
        """Pending-review counts, shown on the Edit Story hub when it opens."""
        campaign_id = self.selected_id()
        self._badge_counts = {
            "memories": len(self._memories.pending(campaign_id))
            if self._memories and campaign_id else 0,
            "rules": len(self._changes.pending(campaign_id))
            if self._changes and campaign_id else 0,
            "simulation": len(self._sims.pending(campaign_id))
            if self._sims and campaign_id else 0,
        }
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
        started = bool(
            campaign_id is not None and self._conversations is not None
            and self._conversations.has_messages(campaign_id))
        self.cast_header.setText("Cast & Journal" if started else "Cast")
        if campaign_id is None or self._characters is None:
            self._refresh_cast_open_button()
            return
        for character in self._characters.cast_for(campaign_id):
            item = QListWidgetItem(f"{character.name} ({character.role})")
            item.setData(Qt.ItemDataRole.UserRole, character.id)
            icon = _portrait_icon(character.portrait)
            if icon is not None:
                item.setIcon(icon)
            self.cast_list.addItem(item)
        self._refresh_cast_open_button()

    def _refresh_cast_open_button(self) -> None:
        if self.cast_list is not None and hasattr(self, "cast_open_button"):
            self.cast_open_button.setEnabled(
                self.cast_list.currentItem() is not None)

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

    def open_character_entry(self) -> None:
        """Journal view: read a cast member's entry. Editing happens in
        Edit Story > Cast, never mid-scene."""
        character_id = self._selected_character_id()
        if character_id is None:
            return
        try:
            character = self._characters.get(character_id)
        except CharacterError:
            return
        dialog = CharacterEditorDialog(self._characters, character, self,
                                       read_only=True)
        try:
            dialog.exec()
        finally:
            dialog.deleteLater()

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

    def load_png_start(self) -> None:
        """Home > Load PNG: import a character card, then chat or adventure."""
        from PySide6.QtWidgets import QFileDialog

        from ..engines.character.pngcard import (
            PngCardError, card_to_start, parse_png_card)
        from .dialogs.png_import import PngStartDialog

        path, _ = QFileDialog.getOpenFileName(
            self, "Load character PNG", "", "PNG images (*.png)")
        if not path:
            return
        try:
            card = parse_png_card(open(path, "rb").read())
        except PngCardError as exc:
            QMessageBox.warning(self, "Not a character PNG", str(exc))
            return
        dialog = PngStartDialog(card, self)
        accepted = dialog.exec() == PngStartDialog.DialogCode.Accepted
        name, mode = dialog.result() if accepted else ("", "")
        dialog.deleteLater()
        if not accepted or not name:
            return
        if self._creator is None:  # minimal wiring (tests, offline shells)
            return
        style, scenario, cast = card_to_start(card, name, mode)
        try:
            campaign = self._creator.create(name, style, scenario, cast)
        except CampaignError as exc:
            QMessageBox.warning(self, "Cannot create story", str(exc))
            return
        self.refresh_campaigns(select_id=campaign.id)
        self.open_campaign(campaign.id)

    def new_campaign(self) -> None:
        if self._creator is None:  # minimal wiring (tests, offline shells)
            name, accepted = QInputDialog.getText(self, "New story", "Name:")
            if not accepted or not name.strip():
                return
            try:
                campaign = self._service.create(name)
            except CampaignError as exc:
                QMessageBox.warning(self, "Cannot create story", str(exc))
                return
            self.refresh_campaigns(select_id=campaign.id)
            return
        from .dialogs.new_campaign import NewCampaignWizard
        wizard = NewCampaignWizard(self, provider_factory=self._provider_factory,
                                   library=self._scenario_library)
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
            QMessageBox.warning(self, "Cannot create story", str(exc))
            return
        self.refresh_campaigns(select_id=campaign.id)
        self.open_campaign(campaign.id)

    def open_edit_hub(self, campaign_id: int) -> None:
        """Extra > Edit Story: edit every part of an ongoing story.
        Nothing is locked here — the disclaimer says what that means."""
        from .dialogs.edit_hub import EditStoryDialog

        QMessageBox.warning(
            self, "Edit with care",
            "You are editing a living story. The AI's context, memories "
            "and undo snapshots were built on the current state — "
            "changing names, cast or the past underneath it can produce "
            "unexpected effects. Save an export first if unsure.")

        counts = dict(getattr(self, "_badge_counts", {}) or {})
        self.refresh_badges()
        sections = [
            ("Story details\u2026",
             "Change the name, premise or world (style stays locked)",
             lambda: self._edit_details(campaign_id), None),
            ("Cast\u2026",
             "Create and manage characters (locked additions once the story begins)",
             lambda: self._edit_cast(campaign_id), None),
            ("Memories\u2026",
             "Inspect, edit or delete what the story remembers",
             lambda: self.open_memories(campaign_id), counts.get("memories")),
            ("World (select)\u2026",
             "Pick a saved world — create and edit worlds in Extra > "
             "World Generator",
             lambda: self.select_world_for_story(campaign_id), None),
            ("Rules\u2026",
             "State-change history, pending queue and the dice log",
             lambda: self.open_rules(campaign_id), counts.get("rules")),
            ("Simulation\u2026",
             "Story clock and off-world events (opt-in)",
             lambda: self.open_sim(campaign_id), counts.get("simulation")),
            ("Export Story\u2026",
             "Save this story as a portable JSON file",
             lambda: self._export_campaign(campaign_id), None),
            ("Delete Story\u2026",
             "Remove this story and everything in it",
             lambda: self._delete_story(campaign_id), None),
        ]
        dialog = EditStoryDialog(self._service.get(campaign_id).name, sections,
                                 parent=self)
        try:
            dialog.exec()
        finally:
            dialog.deleteLater()
        self.refresh_cast()
        self.refresh_badges()

    def _edit_details(self, campaign_id: int) -> None:
        from .dialogs.edit_campaign import EditCampaignDialog
        dialog = EditCampaignDialog(self._service, self._worlds, campaign_id,
                                    parent=self)
        try:
            accepted = dialog.exec() == EditCampaignDialog.DialogCode.Accepted
        finally:
            dialog.deleteLater()
        if not accepted:
            return
        if campaign_id == self._current_id:
            campaign = self._service.get(campaign_id)
            self._update_story_title()
            if self.story is not None:
                self.story.set_campaign(campaign_id, hook=campaign.description)

    def _edit_cast(self, campaign_id: int) -> None:
        from .dialogs.edit_hub import CastManagerDialog
        # Extra > Edit Story is the advanced door: nothing locked. New
        # faces may also simply arrive through play.
        dialog = CastManagerDialog(self._characters, campaign_id, False,
                                   parent=self)
        try:
            dialog.exec()
        finally:
            dialog.deleteLater()

    def edit_campaign(self) -> None:
        """Legacy entry point: hub for the current story."""
        campaign_id = self.selected_id()
        if campaign_id is not None:
            self.open_edit_hub(campaign_id)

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

    def _delete_story(self, campaign_id: int) -> None:
        current = self._service.get(campaign_id)
        answer = QMessageBox.question(
            self,
            "Delete story",
            f"Delete {current.name!r}? This cannot be undone.",
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            self._service.delete(campaign_id)
        except CampaignError as exc:
            QMessageBox.warning(self, "Cannot delete story", str(exc))
            return
        if campaign_id == self._current_id:
            self._select_story(None)
        self.show_home()

    def delete_campaign(self) -> None:
        campaign_id = self.selected_id()
        if campaign_id is not None:
            self._delete_story(campaign_id)

    # ---- memories -------------------------------------------------------------

    def open_memories(self, campaign_id: int | None = None) -> None:
        if campaign_id is None:
            campaign_id = self.selected_id()
        if campaign_id is None:
            QMessageBox.information(self, "No story", "Pick a story first.")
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

    # ---- Extra (drawn in-window: no pop-ups) ----------------------------------------

    def _tool_page(self, attr: str, factory):
        """Lazy page in the stack — created once, reused forever."""
        page = getattr(self, attr, None)
        if page is None:
            page = factory()
            setattr(self, attr, page)
            self._pages.addWidget(page)
        return page

    def _show_page(self, page) -> None:
        self._pages.setCurrentWidget(page)

    def open_world_manager(self) -> None:
        from .dialogs.managers import WorldManagerDialog
        page = self._tool_page(
            "_world_manager_page",
            lambda: WorldManagerDialog(
                self._worlds, self._provider_factory,
                max_tokens=self._config.generation.world_max_tokens,
                on_new=self._world_gen_new,
                on_edit=self._world_edit,
                on_back=self.show_extra))
        page.refresh()
        self._show_page(page)

    def _world_gen_new(self) -> None:
        from .dialogs.world_generator import WorldGeneratorDialog
        page = self._tool_page(
            "_world_gen_page",
            lambda: WorldGeneratorDialog(
                self._worlds, self._provider_factory,
                max_tokens=self._config.generation.world_max_tokens))
        page.on_back = self.open_world_manager
        self._show_page(page)

    def _world_edit(self, world) -> None:
        from .dialogs.world_editor import WorldEditorDialog
        page = self._tool_page(
            "_world_editor_page",
            lambda: WorldEditorDialog(self._worlds, world))
        page.load_world(world)
        page.on_back = self.open_world_manager
        self._show_page(page)

    def open_scenario_manager(self) -> None:
        if self._scenario_library is None:
            QMessageBox.information(self, "Unavailable",
                                    "Scenario library not wired up.")
            return
        from .dialogs.managers import ScenarioManagerDialog
        page = self._tool_page(
            "_scenario_manager_page",
            lambda: ScenarioManagerDialog(
                self._provider_factory, self._worlds, self._scenario_library,
                max_tokens=self._config.generation.scenario_max_tokens,
                on_new=self._scenario_gen_new,
                on_edit=self._scenario_gen_edit,
                on_back=self.show_extra))
        page.refresh()
        self._show_page(page)

    def _scenario_gen_new(self, library_row: dict | None = None) -> None:
        from .dialogs.scenario_generator import ScenarioGeneratorDialog
        page = self._tool_page(
            "_scenario_gen_page",
            lambda: ScenarioGeneratorDialog(
                self._provider_factory, self._worlds, self._scenario_library,
                max_tokens=self._config.generation.scenario_max_tokens))
        page.on_back = self.open_scenario_manager
        page.load_row(library_row)
        self._show_page(page)

    def _scenario_gen_edit(self, library_row: dict) -> None:
        self._scenario_gen_new(library_row)

    def select_world_for_story(self, campaign_id: int) -> None:
        """Edit Story > World is a pure selection now; creation and entry
        editing live in Extra > World Generator."""
        if self._worlds is None:
            QMessageBox.information(self, "Unavailable",
                                    "World system not wired up.")
            return
        worlds = self._worlds.list()
        labels = ["— no world —"] + [w.name for w in worlds]
        current = self._service.get(campaign_id).world_id
        start = 0
        if current is not None:
            ids = [w.id for w in worlds]
            if current in ids:
                start = ids.index(current) + 1
        label, accepted = QInputDialog.getItem(
            self, "World", "Pick a saved world:", labels, start, False)
        if not accepted:
            return
        world_id = None if label == "— no world —" else worlds[
            labels.index(label) - 1].id
        try:
            self._service.assign_world(campaign_id, world_id)
        except CampaignError as exc:
            QMessageBox.warning(self, "Cannot set world", str(exc))
            return
        self.statusBar().showMessage(
            f"World: {label}", 4000)

    # ---- world ------------------------------------------------------------------

    def open_world(self, campaign_id: int | None = None) -> None:
        if campaign_id is None:
            campaign_id = self.selected_id()
        if campaign_id is None:
            QMessageBox.information(self, "No story", "Pick a story first.")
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

    def open_rules(self, campaign_id: int | None = None) -> None:
        if campaign_id is None:
            campaign_id = self.selected_id()
        if campaign_id is None:
            QMessageBox.information(self, "No story", "Pick a story first.")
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

    def open_sim(self, campaign_id: int | None = None) -> None:
        if campaign_id is None:
            campaign_id = self.selected_id()
        if campaign_id is None:
            QMessageBox.information(self, "No story", "Pick a story first.")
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
        from ..engines.simulation.engine import is_due
        clock = self._sims.get_clock_if_exists(campaign_id)
        if clock is None or not is_due(clock, datetime.now(timezone.utc)):
            return
        if self._turn_slot is not None and not self._turn_slot.try_acquire():
            return  # a story turn owns the AI slot right now; check again later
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
            campaign_id = self._pick_story("Export story", "Which story?")
        if campaign_id is not None:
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
            self, "Export story", str(Path.home() / default),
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
            self, "Import story", str(Path.home()),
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

    # ---- ai status ----------------------------------------------------------

    def check_ai(self) -> None:
        self.status_label.setText("AI: checking…")
        worker = _StatusWorker(self._config)
        worker.signals.finished.connect(self._on_status)
        self._pool.start(worker)

    @Slot(bool, str)
    def _on_status(self, ok: bool, message: str) -> None:
        self.status_label.setText(message)

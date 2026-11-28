"""New Campaign wizard: style (locked forever) → scenario → starting cast.

Page 1  name + one of the five narrative styles, each with a one-line
        description; the choice is stored on the campaign and cannot be
        changed later (the wizard says so).
Page 2  starting scenario: three presets, a generated one (AI, from a brief)
        or a blank slate.
Page 3  optional cast tweaks — who starts beside the player.

The dialog only COLLECTS the choices (collect()); writing to the database is
core.creator.CampaignCreator's job, driven by MainWindow.
"""
from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal, Slot
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QRadioButton,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ...engines.narrative.styles import STYLES
from ...engines.scenario import (
    BLANK,
    PRESETS,
    Scenario,
    ScenarioCast,
    ScenarioError,
    generate_scenario,
)
from ...logging_setup import get_logger

_log = get_logger("interface.dialogs.new_campaign")

_GENERATE_INDEX = len(PRESETS)      # list row for "Generate with AI…"
_BLANK_INDEX = len(PRESETS) + 1


class WizardResult:
    def __init__(self, name: str, style: str, scenario: Scenario,
                 cast: list[ScenarioCast]):
        self.name = name
        self.style = style
        self.scenario = scenario
        self.cast = cast


class _GenSignals(QObject):
    done = Signal(object)    # Scenario
    failed = Signal(str)


class _GenerateWorker(QRunnable):
    def __init__(self, provider_factory: Callable, brief: str):
        super().__init__()
        self._provider_factory = provider_factory
        self._brief = brief
        self.signals = _GenSignals()
        self.setAutoDelete(True)

    @Slot()
    def run(self) -> None:
        try:
            scenario = generate_scenario(self._provider_factory(), self._brief)
            self.signals.done.emit(scenario)
        except ScenarioError as exc:
            self.signals.failed.emit(str(exc))
        except Exception as exc:  # provider construction, etc.
            self.signals.failed.emit(str(exc) or exc.__class__.__name__)


class NewCampaignWizard(QDialog):
    def __init__(self, parent=None, provider_factory: Callable | None = None):
        super().__init__(parent)
        self.setWindowTitle("New Story")
        self.resize(640, 560)
        self._provider_factory = provider_factory
        # NOTE: never store QThreadPool.globalInstance() on an attribute —
        # when this wrapper is garbage-collected Python deletes the C++
        # singleton ("shared QObject was deleted directly" → heap crash).
        self._generated: Scenario | None = None
        self._scenario_overrides: dict[str, list[ScenarioCast]] = {}

        root = QVBoxLayout(self)
        self.stack = QStackedWidget()
        root.addWidget(self.stack, stretch=1)

        # ---- page 1: name + style ------------------------------------------
        page1 = QWidget()
        p1 = QVBoxLayout(page1)
        p1.addWidget(QLabel("<b>Story name</b>"))
        self.name_input = QLineEdit()
        self.name_input.setPlaceholderText("e.g. The Ashfall Chronicle")
        p1.addWidget(self.name_input)
        p1.addWidget(QLabel(
            "<b>Narrative style</b> — chosen now and <i>locked for this "
            "campaign</i>:"))
        self.style_buttons: dict[str, QRadioButton] = {}
        from PySide6.QtGui import QFont
        for i, style in enumerate(STYLES.values()):
            button = QRadioButton(style.name)  # radio text is plain, not HTML
            font = QFont()
            font.setBold(True)
            button.setFont(font)
            if i == 0:
                button.setChecked(True)
            p1.addWidget(button)
            note = QLabel(style.description)
            note.setStyleSheet("color:#9fb4cc; padding-left:24px;")
            p1.addWidget(note)
            self.style_buttons[style.id] = button
        p1.addStretch(1)
        self.stack.addWidget(page1)

        # ---- page 2: scenario -----------------------------------------------
        page2 = QWidget()
        p2 = QVBoxLayout(page2)
        p2.addWidget(QLabel("<b>Starting scenario</b>"))
        self.scenario_list = QListWidget()
        for preset in PRESETS:
            self.scenario_list.addItem(QListWidgetItem(
                f"{preset.title} — {preset.tagline}"))
        self.scenario_list.addItem(QListWidgetItem(
            "Generate with AI… — describe a world and let the model build one"))
        self.scenario_list.addItem(QListWidgetItem(BLANK.title + " — " + BLANK.tagline))
        self.scenario_list.setCurrentRow(0)
        self.scenario_list.currentRowChanged.connect(self._on_scenario_row)
        p2.addWidget(self.scenario_list, stretch=1)

        self.brief_row = QHBoxLayout()
        self.brief_input = QLineEdit()
        self.brief_input.setPlaceholderText(
            "One-line brief, e.g. 'nautical horror in a fog-locked port town'")
        self.brief_input.setVisible(False)
        self.generate_button = QPushButton("Generate")
        self.generate_button.setVisible(False)
        self.generate_button.clicked.connect(self._generate)
        self.brief_row.addWidget(self.brief_input, stretch=1)
        self.brief_row.addWidget(self.generate_button)
        p2.addLayout(self.brief_row)

        self.scenario_detail = QLabel("")
        self.scenario_detail.setWordWrap(True)
        self.scenario_detail.setStyleSheet("color:#c8d4e4;")
        p2.addWidget(self.scenario_detail)
        self.stack.addWidget(page2)

        # ---- page 3: cast -----------------------------------------------------
        page3 = QWidget()
        p3 = QVBoxLayout(page3)
        p3.addWidget(QLabel(
            "<b>Starting cast</b> — who the story opens with. The cast "
            "becomes a journal once the story begins: new faces arrive "
            "through play, not by editing."))
        self.cast_table = QTableWidget(0, 3)
        self.cast_table.setHorizontalHeaderLabels(["Name", "Role", "Persona"])
        self.cast_table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch)
        self.cast_table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows)
        p3.addWidget(self.cast_table, stretch=1)
        cast_buttons = QHBoxLayout()
        add_row = QPushButton("Add row")
        add_row.clicked.connect(lambda: self._add_cast_row(ScenarioCast("", "npc", "")))
        remove_row = QPushButton("Remove row")
        remove_row.clicked.connect(self._remove_cast_row)
        cast_buttons.addWidget(add_row)
        cast_buttons.addWidget(remove_row)
        cast_buttons.addStretch(1)
        p3.addLayout(cast_buttons)
        self.stack.addWidget(page3)

        # ---- nav (Qt6 has no Back/Next/Finish standard buttons) ----------------
        nav = QHBoxLayout()
        self.cancel_button = QPushButton("Cancel")
        self.back_button = QPushButton("Back")
        self.next_button = QPushButton("Next")
        self.finish_button = QPushButton("Create Story")
        self.finish_button.setEnabled(False)
        self.back_button.clicked.connect(self._back)
        self.next_button.clicked.connect(self._next)
        self.finish_button.clicked.connect(self.accept)
        self.cancel_button.clicked.connect(self.reject)
        for widget in (self.cancel_button, None, self.back_button,
                       self.next_button, self.finish_button):
            if widget is None:
                nav.addStretch(1)
            else:
                nav.addWidget(widget)
        root.addLayout(nav)

    # ---- scenario helpers -------------------------------------------------------

    def selected_scenario(self) -> Scenario:
        row = self.scenario_list.currentRow()
        if row < len(PRESETS):
            return PRESETS[row]
        if row == _BLANK_INDEX or (
                row == _GENERATE_INDEX and self._generated is None):
            return BLANK
        return self._generated or BLANK

    def _on_scenario_row(self, row: int) -> None:
        generating_row = row == _GENERATE_INDEX
        self.brief_input.setVisible(generating_row)
        self.generate_button.setVisible(generating_row)
        scenario = self.selected_scenario()
        if generating_row and self._generated is None:
            self.scenario_detail.setText(
                "Describe the world you want and press Generate. The model "
                "invent a title, lore seeds and a first scene you can tweak.")
        else:
            self.scenario_detail.setText(self._describe(scenario))

    @staticmethod
    def _describe(scenario: Scenario) -> str:
        if scenario is BLANK:
            return "No world, no cast. The story starts from your first line."
        lines = [f"<b>{scenario.title}</b>"]
        if scenario.description:
            lines.append(scenario.description)
        if scenario.hook:
            lines.append(f"<i>Opening: {scenario.hook}</i>")
        if scenario.entries:
            lines.append("Seeds: " + ", ".join(e.name for e in scenario.entries))
        return "<br>".join(lines)

    @Slot()
    def _generate(self) -> None:
        if self._provider_factory is None:
            self.scenario_detail.setText(
                "No AI backend is connected — start Strata to generate a "
                "scenario, or pick a preset.")
            return
        brief = self.brief_input.text().strip()
        if not brief:
            self.scenario_detail.setText("Write a one-line brief first.")
            return
        self.generate_button.setEnabled(False)
        self.generate_button.setText("Generating…")
        worker = _GenerateWorker(self._provider_factory, brief)
        worker.signals.done.connect(self._on_generated)
        worker.signals.failed.connect(self._on_generate_failed)
        QThreadPool.globalInstance().start(worker)

    @Slot(object)
    def _on_generated(self, scenario: Scenario) -> None:
        self._generated = scenario
        self.generate_button.setEnabled(True)
        self.generate_button.setText("Generate")
        self.scenario_list.item(_GENERATE_INDEX).setText(
            f"Generated: {scenario.title} — {scenario.tagline}")
        self.scenario_list.setCurrentRow(_GENERATE_INDEX)
        self.scenario_detail.setText(self._describe(scenario))
        self._populate_cast(scenario)

    @Slot(str)
    def _on_generate_failed(self, message: str) -> None:
        self.generate_button.setEnabled(True)
        self.generate_button.setText("Generate")
        self.scenario_detail.setText(f"Generation failed: {message}")

    # ---- cast helpers -------------------------------------------------------------

    def _populate_cast(self, scenario: Scenario) -> None:
        self._add_cast_row(ScenarioCast("You (the player)", "player",
                                        "your own origin and goals"))
        for member in scenario.cast:
            self._add_cast_row(member)

    def _add_cast_row(self, member: ScenarioCast) -> None:
        row = self.cast_table.rowCount()
        self.cast_table.insertRow(row)
        self.cast_table.setItem(row, 0, QTableWidgetItem(member.name))
        combo = QComboBox()
        combo.addItems(["player", "npc", "companion"])
        index = combo.findText(member.role)
        combo.setCurrentIndex(max(index, 0))
        self.cast_table.setCellWidget(row, 1, combo)
        self.cast_table.setItem(row, 2, QTableWidgetItem(member.persona))

    def _remove_cast_row(self) -> None:
        row = self.cast_table.currentRow()
        if row >= 0:
            self.cast_table.removeRow(row)

    def collect_cast(self) -> list[ScenarioCast]:
        cast: list[ScenarioCast] = []
        for row in range(self.cast_table.rowCount()):
            name_item = self.cast_table.item(row, 0)
            name = (name_item.text().strip() if name_item else "")
            if not name or name.lower().startswith("you"):
                continue  # the player themself is not a cast row
            combo = self.cast_table.cellWidget(row, 1)
            persona_item = self.cast_table.item(row, 2)
            cast.append(ScenarioCast(
                name=name,
                role=combo.currentText() if combo else "npc",
                persona=persona_item.text().strip() if persona_item else "",
            ))
        return cast

    # ---- navigation ---------------------------------------------------------------

    def _current_page(self) -> int:
        return self.stack.currentIndex()

    def _back(self) -> None:
        self._stash_cast()
        self.stack.setCurrentIndex(max(0, self._current_page() - 1))
        self._sync_nav()
        if self._current_page() == 2:
            self._populate_cast_if_needed()

    def _next(self) -> None:
        page = self._current_page()
        if page == 0 and not self.name_input.text().strip():
            self.name_input.setFocus()
            self.name_input.setPlaceholderText("A name is required…")
            return
        self._stash_cast()
        self.stack.setCurrentIndex(min(2, page + 1))
        self._sync_nav()
        if page + 1 == 2:
            self._populate_cast_if_needed()

    def _populate_cast_if_needed(self) -> None:
        if self.cast_table.rowCount() == 0:
            self._populate_cast(self.selected_scenario())

    def _stash_cast(self) -> None:
        if self._current_page() == 2:
            self._scenario_overrides[self.selected_scenario().key] = \
                self.collect_cast()

    def _sync_nav(self) -> None:
        page = self._current_page()
        self.back_button.setEnabled(page > 0)
        self.next_button.setEnabled(page < 2)
        self.finish_button.setEnabled(page == 2)

    def collect(self) -> WizardResult:
        scenario = self.selected_scenario()
        cast = self._scenario_overrides.get(
            scenario.key, list(scenario.cast))
        return WizardResult(
            name=self.name_input.text().strip(),
            style=next(sid for sid, b in self.style_buttons.items()
                       if b.isChecked()),
            scenario=scenario,
            cast=cast,
        )

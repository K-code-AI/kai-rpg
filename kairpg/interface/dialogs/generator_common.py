"""Shared building blocks for the Extra > generator dialogs.

A ConfigField is one labeled choice with three escapes beyond the option
list: "— AI decides —" (leave it to the model), a per-field dice button
(re-roll just this one), a lock checkbox (global randomize must not touch
it) and optional free-text Custom. Sections collapse so the dialogs stay
calm. Generation always runs off the UI thread through _GeneratorWorker.
"""
from __future__ import annotations

import random
from typing import Callable

from PySide6.QtCore import QObject, QRunnable, Qt, Signal, Slot
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

AI_DECIDE = "— AI decides —"
CUSTOM = "Custom…"


class ConfigField(QWidget):
    """label + combo [+ lock] [+ dice] [+ custom line edit]."""

    changed = Signal()

    def __init__(self, key: str, label: str, options: tuple[str, ...], *,
                 allow_custom: bool = False, default: str | None = None,
                 parent: QWidget | None = None):
        super().__init__(parent)
        self.key = key
        self._allow_custom = allow_custom
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        name = QLabel(label)
        name.setMinimumWidth(150)
        row.addWidget(name)
        self.combo = QComboBox()
        self.combo.addItem(AI_DECIDE)
        for option in options:
            self.combo.addItem(option)
        if allow_custom:
            self.combo.addItem(CUSTOM)
        if default in options:
            self.combo.setCurrentText(default)
        self.combo.currentTextChanged.connect(self._on_choice)
        row.addWidget(self.combo, stretch=1)
        self.dice_button = QPushButton("🎲")
        self.dice_button.setToolTip("Randomize just this field")
        self.dice_button.setFixedWidth(34)
        self.dice_button.clicked.connect(self.reroll)
        row.addWidget(self.dice_button)
        self.lock_check = QCheckBox("lock")
        self.lock_check.setToolTip("Keep this choice when randomizing all")
        row.addWidget(self.lock_check)
        self.custom_edit = QLineEdit()
        self.custom_edit.setPlaceholderText("your own value")
        self.custom_edit.setVisible(False)
        self.custom_edit.textChanged.connect(self.changed)
        row.addWidget(self.custom_edit, stretch=1)

    def _on_choice(self, text: str) -> None:
        self.custom_edit.setVisible(text == CUSTOM)
        self.changed.emit()

    def value(self) -> str | None:
        """None means 'AI decides'."""
        text = self.combo.currentText()
        if text == AI_DECIDE:
            return None
        if text == CUSTOM:
            custom = self.custom_edit.text().strip()
            return custom or None
        return text

    def set_value(self, value: str | None) -> None:
        if not value:
            self.combo.setCurrentText(AI_DECIDE)
        elif self._allow_custom and value not in [
                self.combo.itemText(i) for i in range(self.combo.count())]:
            self.combo.setCurrentText(CUSTOM)
            self.custom_edit.setText(value)
        else:
            self.combo.setCurrentText(value)

    def reroll(self) -> None:
        options = [self.combo.itemText(i) for i in range(self.combo.count())
                   if self.combo.itemText(i) not in (AI_DECIDE, CUSTOM)]
        if options:
            self.combo.setCurrentText(random.choice(options))


class Section(QWidget):
    """Collapsible titled group with its own Randomize-for-section button."""

    def __init__(self, title: str, parent: QWidget | None = None,
                 expanded: bool = True):
        super().__init__(parent)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        self.toggle = QPushButton(("▾  " if expanded else "▸  ") + title)
        self.toggle.setCheckable(True)
        self.toggle.setChecked(expanded)
        self.toggle.setStyleSheet(
            "text-align:left; font-weight:bold; padding:6px;")
        self.toggle.toggled.connect(self._on_toggle)
        header.addWidget(self.toggle, stretch=1)
        self.roll_all = QPushButton("🎲 roll unlocked")
        self.roll_all.setFixedWidth(110)
        self.roll_all.setToolTip("Randomize every unlocked field here")
        header.addWidget(self.roll_all)
        outer.addLayout(header)
        self.body = QWidget()
        self.fields_layout = QVBoxLayout(self.body)
        self.fields_layout.setContentsMargins(12, 4, 0, 8)
        self.body.setVisible(expanded)
        outer.addWidget(self.body)

    def _on_toggle(self, expanded: bool) -> None:
        title = self.toggle.text()[3:]
        self.toggle.setText(("▾  " if expanded else "▸  ") + title)
        self.body.setVisible(expanded)

    def add_field(self, field: ConfigField) -> ConfigField:
        self.fields_layout.addWidget(field)
        return field


class GeneratorWorker(QRunnable):
    """Run one blocking generation callable off the UI thread."""

    class Signals(QObject):
        done = Signal(object)
        failed = Signal(str)

    def __init__(self, work: Callable[[], object]):
        super().__init__()
        self._work = work
        self.signals = GeneratorWorker.Signals()
        self.setAutoDelete(True)

    @Slot()
    def run(self) -> None:
        try:
            self.signals.done.emit(self._work())
        except Exception as exc:  # noqa: BLE001 — surfaced to the user
            self.signals.failed.emit(str(exc) or exc.__class__.__name__)


class ConfigFieldsMixin:
    """Helper for dialogs: register fields, collect values, randomize."""

    def _init_fields(self) -> None:
        self._fields: dict[str, ConfigField] = {}

    def _register(self, field: ConfigField) -> ConfigField:
        self._fields[field.key] = field
        return field

    def field(self, key: str) -> ConfigField:
        return self._fields[key]

    def randomize_unlocked(self) -> None:
        for field_widget in self._fields.values():
            if not field_widget.lock_check.isChecked():
                field_widget.reroll()

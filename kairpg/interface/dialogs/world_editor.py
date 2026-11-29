"""Edit a saved world and its lore entries (opened from World Generator).

Standalone on purpose: worlds are library objects that stories pick; the
campaign-scoped assignment lives in Edit Story > World.
"""
from __future__ import annotations

from typing import Callable

from PySide6.QtWidgets import (
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ...engines.world.model import ENTRY_KINDS, World, WorldEntry
from ...engines.world.service import WorldError, WorldService


class WorldEditorDialog(QWidget):
    def __init__(self, worlds: WorldService, world: World, parent=None):
        super().__init__(parent)
        self._worlds = worlds
        self._world = world
        self.on_back: Callable = lambda: None
        self.setWindowTitle(f"World — {world.name}")
        self.resize(560, 520)
        root = QVBoxLayout(self)

        form = QFormLayout()
        self.name_edit = QLineEdit(world.name)
        self.description_edit = QPlainTextEdit(world.description)
        self.description_edit.setFixedHeight(64)
        form.addRow("Name", self.name_edit)
        form.addRow("Description", self.description_edit)
        root.addLayout(form)

        root.addWidget(QLabel("Lore entries"))
        self.entries = QListWidget()
        self.entries.itemDoubleClicked.connect(lambda _i: self._edit_entry())
        root.addWidget(self.entries, stretch=1)

        row = QHBoxLayout()
        for label, slot in (("Add entry", self._add_entry),
                            ("Edit", self._edit_entry),
                            ("Remove", self._remove_entry)):
            button = QPushButton(label)
            button.clicked.connect(slot)
            row.addWidget(button)
        row.addStretch(1)
        self.save_button = QPushButton("Save world")
        self.save_button.clicked.connect(self._save_meta)
        row.addWidget(self.save_button)
        root.addLayout(row)

        back = QPushButton("◀ Back")
        back.clicked.connect(lambda: self.on_back())
        root.addWidget(back)
        self._reload()

    def load_world(self, world) -> None:
        """Reuse the page for a different world."""
        self._world = world
        self.name_edit.setText(world.name)
        self.description_edit.setPlainText(world.description)
        self._reload()

    def _reload(self) -> None:
        self.entries.clear()
        for entry in self._worlds.list_entries(self._world.id):
            item = QListWidgetItem(f"[{entry.kind}] {entry.name}")
            item.setData(0, entry.id)
            self.entries.addItem(item)

    def _selected_entry(self) -> WorldEntry | None:
        item = self.entries.currentItem()
        if item is None:
            return None
        try:
            return self._worlds.get_entry(int(item.data(0)))
        except WorldError:
            return None

    def _ask_entry(self, existing: WorldEntry | None = None):
        kinds = list(ENTRY_KINDS)
        kind, name, summary, details = (
            (existing.kind, existing.name, existing.summary, existing.details)
            if existing else (kinds[0], "", "", ""))
        kind, ok = QInputDialog.getItem(self, "Entry kind", "Kind:", kinds,
                                        kinds.index(kind), False)
        if not ok:
            return None
        name, ok = QInputDialog.getText(self, "Entry name", "Name:", text=name)
        if not ok or not name.strip():
            return None
        summary, ok = QInputDialog.getText(self, "Entry summary",
                                           "Summary:", text=summary)
        if not ok:
            return None
        details, ok = QInputDialog.getText(self, "Entry details",
                                           "Details:", text=details)
        if not ok:
            return None
        return kind, name.strip(), summary, details

    def _add_entry(self) -> None:
        picked = self._ask_entry()
        if picked is None:
            return
        try:
            self._worlds.add_entry(self._world.id, *picked[:3],
                                   details=picked[3])
        except WorldError as exc:
            QMessageBox.warning(self, "Cannot add entry", str(exc))
            return
        self._reload()

    def _edit_entry(self) -> None:
        entry = self._selected_entry()
        if entry is None:
            return
        picked = self._ask_entry(entry)
        if picked is None:
            return
        try:
            self._worlds.update_entry(
                entry.id, kind=picked[0], name=picked[1],
                summary=picked[2], details=picked[3])
        except WorldError as exc:
            QMessageBox.warning(self, "Cannot update entry", str(exc))
            return
        self._reload()

    def _remove_entry(self) -> None:
        entry = self._selected_entry()
        if entry is None:
            return
        if QMessageBox.question(self, "Remove entry",
                                f"Remove {entry.name!r}?") \
                != QMessageBox.StandardButton.Yes:
            return
        try:
            self._worlds.delete_entry(entry.id)
        except WorldError as exc:
            QMessageBox.warning(self, "Cannot remove entry", str(exc))
            return
        self._reload()

    def _save_meta(self) -> None:
        try:
            self._world = self._worlds.update(
                self._world.id, name=self.name_edit.text(),
                description=self.description_edit.toPlainText())
        except WorldError as exc:
            QMessageBox.warning(self, "Cannot save world", str(exc))
            return
        self.setWindowTitle(f"World — {self._world.name}")
        QMessageBox.information(self, "Saved", "World saved.")

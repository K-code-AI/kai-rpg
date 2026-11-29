"""Extra > management dialogs: the full life cycle of scenarios and worlds.

Both are deliberately thin: the list plus New/Edit/Delete, delegating the
actual creation to the generators (which now also handle editing a saved
row in place).
"""
from __future__ import annotations

from typing import Callable

from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QListWidget,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ...engines.world.service import WorldError, WorldService
from ...storage.repositories import ScenarioLibraryRepository


class ScenarioManagerDialog(QWidget):
    def __init__(self, provider_factory: Callable | None,
                 worlds: WorldService | None,
                 library: ScenarioLibraryRepository | None,
                 parent: QWidget | None = None, *,
                 max_tokens: int = 3000,
                 on_new: Callable | None = None,
                 on_edit: Callable[[dict], None] | None = None,
                 on_back: Callable | None = None):
        super().__init__(parent)
        self._on_new_cb = on_new
        self._on_edit_cb = on_edit
        self.on_back: Callable = on_back or (lambda: None)
        self.setWindowTitle("Scenario Management")
        self.resize(420, 340)
        self._provider_factory = provider_factory
        self._worlds = worlds
        self._library = library
        self._max_tokens = max_tokens
        root = QVBoxLayout(self)
        self.list = QListWidget()
        self.list.itemDoubleClicked.connect(lambda _i: self._edit())
        root.addWidget(self.list, stretch=1)
        row = QHBoxLayout()
        for label, slot in (("New…", self._new), ("Edit…", self._edit),
                            ("Delete…", self._delete)):
            button = QPushButton(label)
            button.clicked.connect(slot)
            row.addWidget(button)
        row.addStretch(1)
        close = QPushButton("◀ Back")
        close.clicked.connect(lambda: self.on_back())
        row.addWidget(close)
        root.addLayout(row)
        self._reload()

    def refresh(self) -> None:
        self._reload()

    def _reload(self) -> None:
        self.list.clear()
        if self._library is None:
            return
        for row in self._library.list():
            self.list.addItem(row["name"])

    def _selected_row(self) -> dict | None:
        if self._library is None or self.list.currentRow() < 0:
            return None
        rows = self._library.list()
        return rows[self.list.currentRow()]

    def refresh(self) -> None:
        self._reload()

    def _open_generator(self, library_row: dict | None) -> None:
        """Hosted mode: hand over to the window's generator page.
        Standalone mode (tests, fallback): wrap the page in a dialog."""
        if self._on_edit_cb is not None:
            if library_row is None:
                self._on_new_cb()
            else:
                self._on_edit_cb(library_row)
            return
        from .scenario_generator import ScenarioGeneratorDialog
        page = ScenarioGeneratorDialog(self._provider_factory, self._worlds,
                                       self._library,
                                       max_tokens=self._max_tokens)
        page.library_row_hook = library_row
        if library_row:
            page.load_row(library_row)
        self._embed(page, "Edit Scenario" if library_row
                    else "Scenario Generator")
        self._reload()

    def _embed(self, widget: QWidget, title: str) -> None:
        from PySide6.QtWidgets import QDialog
        dialog = QDialog(self)
        dialog.setWindowTitle(title)
        dialog.resize(620, 680)
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.addWidget(widget)
        widget.on_back = dialog.accept
        try:
            dialog.exec()
        finally:
            dialog.deleteLater()

    def _new(self) -> None:
        if self._library is None:
            QMessageBox.information(self, "Unavailable",
                                    "Scenario library not wired up.")
            return
        self._open_generator(None)

    def _edit(self) -> None:
        row = self._selected_row()
        if row is None:
            QMessageBox.information(self, "Nothing selected",
                                    "Pick a saved scenario first.")
            return
        self._open_generator(row)

    def _delete(self) -> None:
        row = self._selected_row()
        if row is None:
            return
        answer = QMessageBox.question(
            self, "Delete scenario",
            f"Delete saved scenario {row['name']!r}?")
        if answer != QMessageBox.StandardButton.Yes:
            return
        self._library.delete(int(row["id"]))
        self._reload()


class WorldManagerDialog(QWidget):
    def __init__(self, worlds: WorldService | None,
                 provider_factory: Callable | None = None,
                 parent: QWidget | None = None, *,
                 max_tokens: int = 5000,
                 on_new: Callable | None = None,
                 on_edit: Callable[[object], None] | None = None,
                 on_back: Callable | None = None):
        super().__init__(parent)
        self._max_tokens = max_tokens
        self._on_new_cb = on_new
        self._on_edit_cb = on_edit
        self.on_back: Callable = on_back or (lambda: None)
        self.setWindowTitle("World Management")
        self.resize(420, 340)
        self._worlds = worlds
        self._provider_factory = provider_factory
        root = QVBoxLayout(self)
        self.list = QListWidget()
        self.list.itemDoubleClicked.connect(lambda _i: self._edit())
        root.addWidget(self.list, stretch=1)
        row = QHBoxLayout()
        for label, slot in (("New…", self._new), ("Edit…", self._edit),
                            ("Delete…", self._delete)):
            button = QPushButton(label)
            button.clicked.connect(slot)
            row.addWidget(button)
        row.addStretch(1)
        close = QPushButton("◀ Back")
        close.clicked.connect(lambda: self.on_back())
        row.addWidget(close)
        root.addLayout(row)
        self._reload()

    def refresh(self) -> None:
        self._reload()

    def _reload(self) -> None:
        self.list.clear()
        if self._worlds is None:
            return
        for world in self._worlds.list():
            self.list.addItem(world.name)

    def _selected(self) -> object | None:
        if self._worlds is None or self.list.currentRow() < 0:
            return None
        return self._worlds.list()[self.list.currentRow()]

    def _new(self) -> None:
        if self._on_new_cb is not None:
            self._on_new_cb()
            return
        from .world_generator import WorldGeneratorDialog
        page = WorldGeneratorDialog(self._worlds, self._provider_factory,
                                    max_tokens=self._max_tokens)
        self._embed(page, "World Generator")
        self._reload()

    def _embed(self, widget: QWidget, title: str) -> None:
        from PySide6.QtWidgets import QDialog
        dialog = QDialog(self)
        dialog.setWindowTitle(title)
        dialog.resize(620, 680)
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.addWidget(widget)
        widget.on_back = dialog.accept
        try:
            dialog.exec()
        finally:
            dialog.deleteLater()

    def _edit(self) -> None:
        world = self._selected()
        if world is None:
            QMessageBox.information(self, "Nothing selected",
                                    "Pick a world first.")
            return
        if self._on_edit_cb is not None:
            self._on_edit_cb(world)
            return
        from .world_editor import WorldEditorDialog
        page = WorldEditorDialog(self._worlds, world)
        self._embed(page, f"World — {world.name}")
        self._reload()

    def _delete(self) -> None:
        world = self._selected()
        if world is None:
            return
        answer = QMessageBox.question(
            self, "Delete world",
            f"Delete world {world.name!r}? Stories using it will fall "
            "back to no world.")
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            self._worlds.delete(world.id)
        except WorldError as exc:
            QMessageBox.warning(self, "Cannot delete world", str(exc))
            return
        self._reload()

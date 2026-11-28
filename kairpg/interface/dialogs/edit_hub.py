"""The Edit Story hub: the single doorway to everything editable.

Playing should feel like playing, so the play view has no editors at all.
This dialog — opened from the home screen or File > Edit Story — lists the
sections; picking one opens its dedicated dialog. Pending-review counts
ride along as "(n)" so the player can see at a glance if anything waits.
"""
from __future__ import annotations

from typing import Callable, Sequence

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
)

from ...engines.character.service import CharacterError, CharacterService
from .character_editor import CharacterEditorDialog


class EditStoryDialog(QDialog):
    """A plain launcher list: (label, tooltip, callback, pending_count)."""

    def __init__(self, story_name: str,
                 sections: Sequence[tuple[str, str, Callable[[], None],
                                          int | None]],
                 parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Edit Story — {story_name}")
        self.resize(380, 380)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(
            "Everything that changes the story lives here — never while "
            "you are mid-scene."))
        self.list = QListWidget()
        for label, tip, callback, pending in sections:
            text = f"{label}   ({pending} waiting)" if pending else label
            item = QListWidgetItem(text)
            if tip:
                item.setToolTip(tip)
            item.setData(Qt.ItemDataRole.UserRole, callback)
            self.list.addItem(item)
        self.list.itemActivated.connect(self._run)
        layout.addWidget(self.list, stretch=1)
        row = QHBoxLayout()
        row.addStretch(1)
        open_button = QPushButton("Open")
        open_button.setDefault(True)
        open_button.clicked.connect(
            lambda: self._run(self.list.currentItem()))
        close_button = QPushButton("Done")
        close_button.clicked.connect(self.accept)
        row.addWidget(open_button)
        row.addWidget(close_button)
        layout.addLayout(row)

    def _run(self, item: QListWidgetItem | None) -> None:
        if item is None:
            return
        callback = item.data(Qt.ItemDataRole.UserRole)
        if callable(callback):
            callback()


class CastManagerDialog(QDialog):
    """Cast editing, off the play screen. New faces and removals lock once
    the story has begun — the journal is the record of who was there."""

    def __init__(self, characters: CharacterService, campaign_id: int,
                 started: bool, parent=None):
        super().__init__(parent)
        self._characters = characters
        self._campaign_id = campaign_id
        self._started = started
        self.setWindowTitle("Cast")
        self.resize(360, 320)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(
            "The cast is locked once the story begins — new faces arrive "
            "through play." if started else
            "Build the cast before the story begins."))
        self.list = QListWidget()
        layout.addWidget(self.list, stretch=1)
        row = QHBoxLayout()
        self.new_button = QPushButton("New")
        self.new_button.clicked.connect(self._new_character)
        self.add_button = QPushButton("Add existing")
        self.add_button.clicked.connect(self._add_existing)
        self.edit_button = QPushButton("Edit")
        self.edit_button.clicked.connect(self._edit_selected)
        self.remove_button = QPushButton("Remove")
        self.remove_button.setToolTip("Remove from this story (keeps the character)")
        self.remove_button.clicked.connect(self._remove_selected)
        for button in (self.new_button, self.add_button, self.edit_button,
                       self.remove_button):
            row.addWidget(button)
        layout.addLayout(row)
        self.list.currentItemChanged.connect(self._refresh_buttons)
        for button in (self.new_button, self.add_button, self.remove_button):
            button.setEnabled(not started)
            if started:
                button.setToolTip("Locked once the story begins")
        self._reload()

    def _reload(self) -> None:
        self.list.clear()
        for character in self._characters.cast_for(self._campaign_id):
            item = QListWidgetItem(f"{character.name} ({character.role})")
            item.setData(Qt.ItemDataRole.UserRole, character.id)
            self.list.addItem(item)
        self._refresh_buttons()

    def _refresh_buttons(self, *_args) -> None:
        has_selection = self.list.currentItem() is not None
        self.edit_button.setEnabled(has_selection)
        self.remove_button.setEnabled(has_selection and not self._started)

    def _selected_id(self) -> int | None:
        item = self.list.currentItem()
        return int(item.data(Qt.ItemDataRole.UserRole)) if item else None

    def _new_character(self) -> None:
        dialog = CharacterEditorDialog(self._characters, None, self)
        try:
            accepted = dialog.exec() == CharacterEditorDialog.DialogCode.Accepted
            character_id = dialog.saved_character_id if accepted else None
        finally:
            dialog.deleteLater()
        if character_id is not None:
            try:
                self._characters.add_to_campaign(self._campaign_id, character_id)
            except CharacterError as exc:
                QMessageBox.warning(self, "Cannot add to cast", str(exc))
        self._reload()

    def _add_existing(self) -> None:
        cast_ids = {c.id for c in self._characters.cast_for(self._campaign_id)}
        candidates = [c for c in self._characters.list() if c.id not in cast_ids]
        if not candidates:
            QMessageBox.information(self, "No characters",
                                    "No other characters to add yet.")
            return
        labels = [f"{c.name} ({c.role})" for c in candidates]
        label, accepted = QInputDialog.getItem(self, "Add character",
                                               "Character:", labels, 0, False)
        if not accepted:
            return
        chosen = candidates[labels.index(label)]
        try:
            self._characters.add_to_campaign(self._campaign_id, chosen.id)
        except CharacterError as exc:
            QMessageBox.warning(self, "Cannot add to cast", str(exc))
            return
        self._reload()

    def _edit_selected(self) -> None:
        character_id = self._selected_id()
        if character_id is None:
            return
        try:
            character = self._characters.get(character_id)
        except CharacterError:
            return
        dialog = CharacterEditorDialog(self._characters, character, self)
        try:
            dialog.exec()
        finally:
            dialog.deleteLater()
        self._reload()

    def _remove_selected(self) -> None:
        character_id = self._selected_id()
        if character_id is None:
            return
        try:
            self._characters.remove_from_campaign(self._campaign_id,
                                                  character_id)
        except CharacterError as exc:
            QMessageBox.warning(self, "Cannot remove", str(exc))
            return
        self._reload()

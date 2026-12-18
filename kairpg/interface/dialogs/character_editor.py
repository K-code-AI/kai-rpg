"""Character sheet editor: all persona fields + a knowledge list.

Reused for create and edit. On accept, `apply_to(service)` creates or updates
the character and syncs knowledge (adds new facts, removes deleted ones).
"""
from __future__ import annotations

import base64

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ...engines.character.model import ROLES, Character
from ...engines.character.pngcard import PngCardError, card_to_sheet, parse_png_card
from ...engines.character.service import CharacterError, CharacterService
from ..scroll import scrollable

_LONG_FIELDS = (
    ("personality", "Personality"),
    ("background", "Background"),
    ("motivations", "Motivations"),
    ("goals", "Goals"),
    ("fears", "Fears"),
    ("speech", "Speech patterns"),
    ("appearance", "Appearance"),
)


class CharacterEditorDialog(QDialog):
    def __init__(self, service: CharacterService, character: Character | None = None,
                 parent: QWidget | None = None, *, read_only: bool = False):
        super().__init__(parent)
        self._service = service
        self._character = character
        self._read_only = read_only
        self._existing_knowledge: dict[str, int] = {}  # fact -> knowledge id
        if read_only:
            self.setWindowTitle(f"Journal — {character.name if character else ''}")
        else:
            self.setWindowTitle("Character" if character is None
                                else f"Edit — {character.name}")
        self.setMinimumWidth(520)
        self._build_ui()
        if character is not None:
            self._load(character)
        if read_only:
            self._lock_fields()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        body = QWidget()  # everything scrollable; buttons stay pinned below
        body_layout = QVBoxLayout(body)
        form = QFormLayout()

        self.name_edit = QLineEdit()
        form.addRow("Name *", self.name_edit)

        self.role_combo = QComboBox()
        self.role_combo.addItems(ROLES)
        form.addRow("Role", self.role_combo)

        self.emotional_edit = QLineEdit()
        form.addRow("Currently feeling", self.emotional_edit)

        # Portrait: a character PNG's image, or any PNG chosen as a picture.
        self.portrait_label = QLabel()
        self.portrait_label.setFixedSize(96, 96)
        self.portrait_label.setScaledContents(False)
        self.portrait_label.setStyleSheet("border: 1px solid palette(mid);")
        self.portrait_label.setAlignment(Qt.AlignCenter)
        self._portrait_b64 = ""
        portrait_row = QHBoxLayout()
        portrait_row.addWidget(self.portrait_label)
        portrait_buttons = QVBoxLayout()
        self.portrait_import_button = QPushButton("Import PNG…")
        self.portrait_import_button.setToolTip(
            "Character card PNG (SillyTavern-style) or any image")
        self.portrait_import_button.clicked.connect(self._import_png)
        self.portrait_clear_button = QPushButton("Remove")
        self.portrait_clear_button.clicked.connect(self._clear_portrait)
        portrait_buttons.addWidget(self.portrait_import_button)
        portrait_buttons.addWidget(self.portrait_clear_button)
        portrait_buttons.addStretch(1)
        portrait_row.addLayout(portrait_buttons)
        form.addRow("Portrait", portrait_row)

        self.fields: dict[str, QPlainTextEdit] = {}
        for attr, label in _LONG_FIELDS:
            edit = QPlainTextEdit()
            edit.setFixedHeight(56)
            edit.setTabChangesFocus(True)
            self.fields[attr] = edit
            form.addRow(label, edit)
        body_layout.addLayout(form)

        body_layout.addWidget(QLabel("Knowledge (what only this character knows)"))
        self.knowledge_list = QListWidget()
        self.knowledge_list.setMinimumHeight(90)
        body_layout.addWidget(self.knowledge_list)

        add_row = QHBoxLayout()
        self.knowledge_input = QLineEdit()
        self.knowledge_input.setPlaceholderText("Add a fact this character knows…")
        self.knowledge_input.returnPressed.connect(self._add_fact)
        add_button = QPushButton("Add")
        add_button.clicked.connect(self._add_fact)
        remove_button = QPushButton("Remove selected")
        remove_button.clicked.connect(self._remove_fact)
        add_row.addWidget(self.knowledge_input)
        add_row.addWidget(add_button)
        add_row.addWidget(remove_button)
        body_layout.addLayout(add_row)
        layout.addWidget(scrollable(body), stretch=1)

        if read_only := getattr(self, "_read_only", False):
            self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
            self.buttons.rejected.connect(self.reject)
        else:
            self.buttons = QDialogButtonBox(
                QDialogButtonBox.StandardButton.Ok
                | QDialogButtonBox.StandardButton.Cancel
            )
            self.buttons.accepted.connect(self._on_accept)
            self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)

    def _lock_fields(self) -> None:
        """Journal view: everything readable, nothing editable."""
        self.name_edit.setEnabled(False)
        self.role_combo.setEnabled(False)
        self.emotional_edit.setEnabled(False)
        for edit in self.fields.values():
            edit.setEnabled(False)
        self.knowledge_input.setEnabled(False)
        self.portrait_import_button.setEnabled(False)
        self.portrait_clear_button.setEnabled(False)
        for button in self.buttons.parent().findChildren(QPushButton):
            if button.text() in ("Add", "Remove selected"):
                button.setEnabled(False)

    def _load(self, character: Character) -> None:
        self.name_edit.setText(character.name)
        self.role_combo.setCurrentText(character.role)
        self.emotional_edit.setText(character.emotional_state)
        if character.portrait:
            self._set_portrait(character.portrait)
        for attr, edit in self.fields.items():
            edit.setPlainText(getattr(character, attr))
        for fact in self._service.knowledge_for(character.id):
            self._existing_knowledge[fact.fact] = fact.id
            self.knowledge_list.addItem(fact.fact)

    # ---- portrait ---------------------------------------------------------

    def _set_portrait(self, b64: str) -> None:
        self._portrait_b64 = b64
        pixmap = QPixmap()
        if b64 and pixmap.loadFromData(base64.b64decode(b64)):
            self.portrait_label.setPixmap(
                pixmap.scaled(96, 96, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        else:
            self.portrait_label.clear()

    def _clear_portrait(self) -> None:
        self._portrait_b64 = ""
        self.portrait_label.clear()

    def _import_png(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Import character PNG", "", "PNG images (*.png)")
        if not path:
            return
        try:
            data = open(path, "rb").read()
        except OSError as exc:
            QMessageBox.warning(self, "Cannot read PNG", str(exc))
            return
        self._set_portrait(base64.b64encode(data).decode("ascii"))
        try:
            card = parse_png_card(data)
        except PngCardError:
            return  # plain image: keep it as the portrait, no fields to fill
        sheet = card_to_sheet(card)
        if card.name and not self.name_edit.text().strip():
            self.name_edit.setText(card.name)
        if card.personality:
            self.fields["personality"].setPlainText(card.personality)
        if sheet["background"]:
            self.fields["background"].setPlainText(sheet["background"])
        if sheet["speech"]:
            self.fields["speech"].setPlainText(sheet["speech"])

    def _add_fact(self) -> None:
        fact = self.knowledge_input.text().strip()
        if not fact:
            return
        existing = {self.knowledge_list.item(i).text() for i in range(self.knowledge_list.count())}
        if fact in existing:
            self.knowledge_input.clear()
            return
        self.knowledge_list.addItem(fact)
        self.knowledge_input.clear()

    def _remove_fact(self) -> None:
        row = self.knowledge_list.currentRow()
        if row >= 0:
            self.knowledge_list.takeItem(row)

    def _collect(self) -> dict[str, str]:
        values = {attr: edit.toPlainText().strip() for attr, edit in self.fields.items()}
        values["role"] = self.role_combo.currentText()
        values["emotional_state"] = self.emotional_edit.text().strip()
        values["portrait"] = self._portrait_b64
        return values

    def _on_accept(self) -> None:
        if not self.name_edit.text().strip():
            QMessageBox.warning(self, "Missing name", "A character needs a name.")
            return
        try:
            self._commit()
        except CharacterError as exc:
            QMessageBox.warning(self, "Cannot save character", str(exc))
            return
        self.accept()

    def _commit(self) -> None:
        values = self._collect()  # includes "role" and "emotional_state"
        if self._character is None:
            created = self._service.create(self.name_edit.text(), **values)
            target_id = created.id
        else:
            updated = self._service.update(
                self._character.id, name=self.name_edit.text(), **values
            )
            target_id = updated.id
        # sync knowledge
        desired = {self.knowledge_list.item(i).text() for i in range(self.knowledge_list.count())}
        current = {fact.fact: fact.id for fact in self._service.knowledge_for(target_id)}
        for fact in desired - current.keys():
            self._service.add_knowledge(target_id, fact)
        for fact, knowledge_id in current.items():
            if fact not in desired:
                self._service.remove_knowledge(knowledge_id)

    @property
    def saved_character_id(self) -> int | None:
        if self._character is not None:
            return self._character.id
        found = {c.name: c.id for c in self._service.list()}.get(self.name_edit.text().strip())
        return found

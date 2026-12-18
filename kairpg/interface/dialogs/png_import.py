"""Start-from-PNG dialog: preview a character card, pick chat or adventure.

Shown after a PNG is loaded from the home screen. The name is editable
(cards sometimes carry placeholder names); the mode chooses how the card
becomes a game — a direct chat, or a small RPG adventure around it.
"""
from __future__ import annotations

import base64

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QRadioButton,
    QVBoxLayout,
)

from ...engines.character.pngcard import MODE_ADVENTURE, MODE_CHAT, PngCard


class PngStartDialog(QDialog):
    def __init__(self, card: PngCard, parent=None):
        super().__init__(parent)
        self._card = card
        self.setWindowTitle("Load character PNG")
        self.setMinimumWidth(420)

        root = QVBoxLayout(self)

        top = QHBoxLayout()
        portrait = QLabel()
        portrait.setFixedSize(96, 96)
        portrait.setAlignment(Qt.AlignmentFlag.AlignCenter)
        portrait.setStyleSheet("border: 1px solid palette(mid);")
        pixmap = QPixmap()
        if card.png and pixmap.loadFromData(card.png):
            portrait.setPixmap(pixmap.scaled(
                96, 96, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        top.addWidget(portrait)

        side = QVBoxLayout()
        side.addWidget(QLabel("<b>Imported from PNG</b>"))
        self.name_edit = QLineEdit(card.name)
        self.name_edit.setPlaceholderText("Character name")
        side.addWidget(self.name_edit)
        top.addLayout(side, stretch=1)
        root.addLayout(top)

        blurb = card.description or card.personality
        if blurb:
            about = QLabel(blurb)
            about.setWordWrap(True)
            about.setStyleSheet("color:#9fb4cc;")
            root.addWidget(about)

        modes = QGroupBox("Start as")
        mode_box = QVBoxLayout(modes)
        self.chat_radio = QRadioButton(
            f"Chat with {card.name or 'them'} — direct conversation")
        self.adventure_radio = QRadioButton(
            f"RPG adventure — play a story around {card.name or 'them'}")
        self.chat_radio.setChecked(True)
        mode_box.addWidget(self.chat_radio)
        mode_box.addWidget(self.adventure_radio)
        root.addWidget(modes)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    def result(self) -> tuple[str, str]:
        """(name, mode) — call after accept()."""
        mode = MODE_ADVENTURE if self.adventure_radio.isChecked() else MODE_CHAT
        return self.name_edit.text().strip(), mode
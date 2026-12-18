"""Start-from-PNG dialog: preview a card and confirm before it becomes a game.

The kind (character chat vs world adventure) is detected from the card
itself — tags and description phrasing — not chosen here. The name stays
editable because cards sometimes carry placeholder names.
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QVBoxLayout,
)

from ...engines.character.pngcard import KIND_SCENARIO, PngCard, detect_kind

_KIND_BLURB = {
    KIND_SCENARIO: "Scenario card — starts an RPG adventure in this world.",
}
_CHARACTER_BLURB = "Character card — starts a 1-on-1 chat with them."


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
        kind = detect_kind(card)
        kind_label = QLabel("<b>" + _KIND_BLURB.get(kind, _CHARACTER_BLURB) + "</b>")
        kind_label.setWordWrap(True)
        side.addWidget(kind_label)
        self.name_edit = QLineEdit(card.name)
        self.name_edit.setPlaceholderText("Story / character name")
        side.addWidget(self.name_edit)
        top.addLayout(side, stretch=1)
        root.addLayout(top)

        blurb = card.description or card.personality
        if blurb:
            about = QLabel(blurb[:600])
            about.setWordWrap(True)
            about.setStyleSheet("color:#9fb4cc;")
            root.addWidget(about)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    def result(self) -> str:
        """The (possibly edited) name — call after accept()."""
        return self.name_edit.text().strip()
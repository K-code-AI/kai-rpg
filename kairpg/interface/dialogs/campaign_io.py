"""Campaign file IO dialogs: import preview with a (possibly renamed) target."""
from __future__ import annotations

from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QLabel,
    QLineEdit,
    QVBoxLayout,
    QWidget,
)

from ...core.portable import CampaignDocument


class ImportPreviewDialog(QDialog):
    """Show what the document contains; let a name collision be resolved here."""

    def __init__(self, document: CampaignDocument, suggested_name: str,
                 parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle("Import campaign")
        self.setMinimumWidth(420)
        layout = QVBoxLayout(self)

        world = "yes" if document.world is not None else "no"
        messages = sum(len(c.messages) for c in document.conversations)
        mech = document.mechanics
        layout.addWidget(QLabel(
            f"Campaign: <b>{suggested_name}</b><br>"
            f"World included: {world}<br>"
            f"Conversations: {len(document.conversations)} ({messages} messages)<br>"
            f"Characters: {len(document.characters)}<br>"
            f"Memories: {len(document.memories)}<br>"
            f"Mechanics: {len(mech.stats)} stats, {len(mech.inventory)} items, "
            f"{len(mech.dice_log)} rolls, {len(mech.state_changes)} state changes<br>"
            f"Simulation: {len(document.simulation.events)} events"
        ))
        layout.addWidget(QLabel("Import creates a new campaign; nothing existing "
                                "is overwritten. Characters are reused by name."))
        row = QLabel("Import as:")
        layout.addWidget(row)
        self.name_input = QLineEdit(suggested_name)
        layout.addWidget(self.name_input)

        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)

    def chosen_name(self) -> str:
        return self.name_input.text().strip()

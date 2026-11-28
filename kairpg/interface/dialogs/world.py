"""World dialog: manage authored worlds, assign one to the campaign, edit lore.

Worlds are static canon; deleting a world detaches it from campaigns (the FK
sets campaign.world_id back to NULL) — campaigns and their stories survive.
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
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

from ...core.campaigns import CampaignError, CampaignService
from ...engines.world.model import ENTRY_KINDS, WorldEntry
from ...engines.world.service import WorldError, WorldService

UserRoleWorldId = Qt.ItemDataRole.UserRole
UserRoleEntryId = Qt.ItemDataRole.UserRole


class EntryEditorDialog(QDialog):
    def __init__(self, parent: QWidget | None, entry: WorldEntry | None = None):
        super().__init__(parent)
        self._entry = entry
        self.setWindowTitle("Lore entry" if entry is None else f"Edit — {entry.name}")
        self.setMinimumWidth(460)
        form = QFormLayout(self)
        self.kind_combo = QComboBox()
        self.kind_combo.addItems(ENTRY_KINDS)
        form.addRow("Kind", self.kind_combo)
        self.name_edit = QLineEdit()
        form.addRow("Name *", self.name_edit)
        self.summary_edit = QPlainTextEdit()
        self.summary_edit.setFixedHeight(70)
        self.summary_edit.setTabChangesFocus(True)
        form.addRow("Summary", self.summary_edit)
        self.details_edit = QPlainTextEdit()
        self.details_edit.setFixedHeight(120)
        self.details_edit.setTabChangesFocus(True)
        form.addRow("Details", self.details_edit)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)
        if entry is not None:
            self.kind_combo.setCurrentText(entry.kind)
            self.name_edit.setText(entry.name)
            self.summary_edit.setPlainText(entry.summary)
            self.details_edit.setPlainText(entry.details)

    def _on_accept(self) -> None:
        if not self.name_edit.text().strip():
            QMessageBox.warning(self, "Missing name", "An entry needs a name.")
            return
        self.accept()

    @property
    def values(self) -> dict[str, str]:
        return {
            "kind": self.kind_combo.currentText(),
            "name": self.name_edit.text(),
            "summary": self.summary_edit.toPlainText(),
            "details": self.details_edit.toPlainText(),
        }


class WorldDialog(QDialog):
    def __init__(
        self,
        worlds: WorldService,
        campaigns: CampaignService,
        campaign_id: int,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self._worlds = worlds
        self._campaigns = campaigns
        self._campaign_id = campaign_id
        self.setWindowTitle("Worlds & lore")
        self.setMinimumSize(560, 520)
        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)

        layout.addWidget(QLabel("Worlds"))
        world_row = QHBoxLayout()
        self.world_combo = QComboBox()
        self.world_combo.currentIndexChanged.connect(self.refresh_entries)
        world_row.addWidget(self.world_combo, stretch=1)
        for label, slot in (
            ("New", self.new_world), ("Edit", self.edit_world), ("Delete", self.delete_world),
        ):
            button = QPushButton(label)
            button.clicked.connect(slot)
            world_row.addWidget(button)
        layout.addLayout(world_row)

        assign_row = QHBoxLayout()
        self.assign_button = QPushButton("Set as this campaign's world")
        self.assign_button.clicked.connect(self.assign_to_campaign)
        self.clear_button = QPushButton("Clear")
        self.clear_button.clicked.connect(self.clear_from_campaign)
        assign_row.addWidget(self.assign_button)
        assign_row.addWidget(self.clear_button)
        assign_row.addStretch(1)
        self.world_label = QLabel("")
        assign_row.addWidget(self.world_label)
        layout.addLayout(assign_row)

        layout.addWidget(QLabel("Lore entries"))
        self.entry_list = QListWidget()
        layout.addWidget(self.entry_list, stretch=1)
        entry_row = QHBoxLayout()
        for label, slot in (
            ("New entry", self.new_entry), ("Edit entry", self.edit_entry),
            ("Delete entry", self.delete_entry),
        ):
            button = QPushButton(label)
            button.clicked.connect(slot)
            entry_row.addWidget(button)
        entry_row.addStretch(1)
        layout.addLayout(entry_row)

    # ---- state ---------------------------------------------------------------

    def selected_world_id(self) -> int | None:
        return self.world_combo.currentData()

    def refresh(self) -> None:
        current = self.selected_world_id()
        self.world_combo.blockSignals(True)
        self.world_combo.clear()
        self.world_combo.addItem("(no world)", None)
        for world in self._worlds.list():
            self.world_combo.addItem(world.name, world.id)
            if world.id == current:
                self.world_combo.setCurrentIndex(self.world_combo.count() - 1)
        self.world_combo.blockSignals(False)
        campaign = self._campaigns.get(self._campaign_id)
        if campaign.world_id is None:
            self.world_label.setText("Campaign: no world")
        else:
            name = self._worlds.get(campaign.world_id).name
            self.world_label.setText(f"Campaign: {name}")
        self.refresh_entries()

    def refresh_entries(self) -> None:
        self.entry_list.clear()
        world_id = self.selected_world_id()
        if world_id is None:
            return
        for entry in self._worlds.list_entries(world_id):
            text = f"[{entry.kind}] {entry.name}"
            if entry.summary:
                text += f" — {entry.summary[:60]}"
            self.entry_list.addItem(text)

    # ---- world actions ----------------------------------------------------------

    def new_world(self) -> None:
        from PySide6.QtWidgets import QInputDialog
        name, ok = QInputDialog.getText(self, "New world", "Name:")
        if not ok or not name.strip():
            return
        try:
            world = self._worlds.create(name)
        except WorldError as exc:
            QMessageBox.warning(self, "Cannot create world", str(exc))
            return
        self.refresh()
        self.edit_world(world.id)

    def edit_world(self, world_id: int | None = None) -> None:
        world_id = world_id if world_id is not None else self.selected_world_id()
        if world_id is None:
            return
        world = self._worlds.get(world_id)
        from PySide6.QtWidgets import QInputDialog
        fields = ("name", "genre", "tone", "description")
        values = {}
        for field in fields:
            label = field.capitalize()
            text, ok = QInputDialog.getText(self, f"Edit world — {label}", f"{label}:",
                                            text=getattr(world, field))
            if not ok:
                return
            values[field] = text
        try:
            self._worlds.update(world_id, **values)
        except WorldError as exc:
            QMessageBox.warning(self, "Cannot update world", str(exc))
            return
        self.refresh()

    def delete_world(self) -> None:
        world_id = self.selected_world_id()
        if world_id is None:
            return
        answer = QMessageBox.question(
            self, "Delete world",
            "Delete this world and all its lore entries? Campaigns using it "
            "will simply have no world.",
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            self._worlds.delete(world_id)
        except WorldError as exc:
            QMessageBox.warning(self, "Cannot delete world", str(exc))
            return
        self.refresh()

    def assign_to_campaign(self) -> None:
        world_id = self.selected_world_id()
        if world_id is None:
            return
        try:
            self._campaigns.assign_world(self._campaign_id, world_id)
        except CampaignError as exc:
            QMessageBox.warning(self, "Cannot assign world", str(exc))
            return
        self.refresh()

    def clear_from_campaign(self) -> None:
        try:
            self._campaigns.assign_world(self._campaign_id, None)
        except CampaignError as exc:
            QMessageBox.warning(self, "Cannot clear world", str(exc))
            return
        self.refresh()

    # ---- entry actions ------------------------------------------------------------

    def _selected_entry_id(self) -> int | None:
        world_id = self.selected_world_id()
        row = self.entry_list.currentRow()
        if world_id is None or row < 0:
            return None
        entries = self._worlds.list_entries(world_id)
        return entries[row].id if row < len(entries) else None

    def new_entry(self) -> None:
        world_id = self.selected_world_id()
        if world_id is None:
            QMessageBox.information(self, "No world", "Create or pick a world first.")
            return
        dialog = EntryEditorDialog(self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            self._worlds.add_entry(world_id, **dialog.values)
        except WorldError as exc:
            QMessageBox.warning(self, "Cannot add entry", str(exc))
            return
        self.refresh_entries()

    def edit_entry(self) -> None:
        entry_id = self._selected_entry_id()
        if entry_id is None:
            return
        entry = self._worlds.get_entry(entry_id)
        dialog = EntryEditorDialog(self, entry)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            self._worlds.update_entry(entry_id, **dialog.values)
        except WorldError as exc:
            QMessageBox.warning(self, "Cannot update entry", str(exc))
            return
        self.refresh_entries()

    def delete_entry(self) -> None:
        entry_id = self._selected_entry_id()
        if entry_id is None:
            return
        try:
            self._worlds.delete_entry(entry_id)
        except WorldError as exc:
            QMessageBox.warning(self, "Cannot delete entry", str(exc))
            return
        self.refresh_entries()

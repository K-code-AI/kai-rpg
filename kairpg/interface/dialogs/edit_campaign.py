"""Edit Campaign: change the mutable facts of an on-going campaign.

Name, description (the scenario premise) and the assigned world can be
tweaked mid-campaign. The narrative style is deliberately NOT editable —
it was locked at creation, and the dialog says so.
"""
from __future__ import annotations

from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QVBoxLayout,
)

from ...core.campaigns import CampaignError, CampaignService
from ...engines.narrative.styles import get_style
from ...engines.world.service import WorldService


class EditCampaignDialog(QDialog):
    def __init__(
        self,
        campaigns: CampaignService,
        worlds: WorldService | None,
        campaign_id: int,
        parent=None,
    ):
        super().__init__(parent)
        self._campaigns = campaigns
        self._worlds = worlds
        self._campaign_id = campaign_id
        self.setWindowTitle("Edit Campaign")
        self.resize(480, 360)

        campaign = campaigns.get(campaign_id)
        layout = QVBoxLayout(self)

        layout.addWidget(QLabel("Name"))
        self.name_input = QLineEdit(campaign.name)
        layout.addWidget(self.name_input)

        layout.addWidget(QLabel("Description / premise"))
        self.description_input = QPlainTextEdit(campaign.description)
        self.description_input.setFixedHeight(96)
        layout.addWidget(self.description_input)

        layout.addWidget(QLabel("World"))
        self.world_combo = QComboBox()
        self.world_combo.addItem("— none —", None)
        self._world_ids: list[int] = []
        if worlds is not None:
            for world in worlds.list():
                self.world_combo.addItem(world.name, world.id)
                self._world_ids.append(world.id)
        if campaign.world_id is not None:
            index = self.world_combo.findData(campaign.world_id)
            if index >= 0:
                self.world_combo.setCurrentIndex(index)
        layout.addWidget(self.world_combo)

        try:
            style_name = get_style(campaign.style).name
        except KeyError:
            style_name = campaign.style
        locked = QLabel(f"Style: {style_name} (locked at campaign creation)")
        locked.setStyleSheet("color:#9fb4cc;")
        layout.addWidget(locked)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save
            | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _save(self) -> None:
        name = self.name_input.text().strip()
        if not name:
            QMessageBox.warning(self, "Cannot save", "The name must not be empty.")
            return
        try:
            if name != self._campaigns.get(self._campaign_id).name:
                self._campaigns.rename(self._campaign_id, name)
            self._campaigns.set_description(
                self._campaign_id, self.description_input.toPlainText())
            self._campaigns.assign_world(
                self._campaign_id, self.world_combo.currentData())
        except CampaignError as exc:
            QMessageBox.warning(self, "Cannot save", str(exc))
            return
        self.accept()

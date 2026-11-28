"""Main window: campaign management + story pane + Strata connection status.

Phase 2: the story pane streams generations (see story_pane.py). All network
work runs on QThreadPool workers; the window never blocks.
"""
from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, Signal, Slot
from PySide6.QtWidgets import (
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..ai.discovery import DiscoveryError, StrataEndpoint, resolve
from ..config import Config
from ..core.campaigns import Campaign, CampaignError, CampaignService
from ..core.story import ConversationService, StoryService
from ..logging_setup import get_logger
from .story_pane import StoryPane

_log = get_logger("interface.main_window")


def format_strata_status(endpoint: StrataEndpoint) -> str:
    context = f" · {endpoint.max_context // 1024}k ctx" if endpoint.max_context else ""
    return f"Strata: {endpoint.model_id}{context}"


class _StatusSignals(QObject):
    finished = Signal(bool, str)  # ok, message


class _StatusWorker(QRunnable):
    """Resolve the Strata endpoint off the UI thread."""

    def __init__(self, config: Config):
        super().__init__()
        self._config = config
        self.signals = _StatusSignals()
        self.setAutoDelete(True)

    @Slot()
    def run(self) -> None:  # pragma: no cover - exercised via MainWindow test wiring
        try:
            endpoint = resolve(self._config, timeout=3.0)
        except DiscoveryError as exc:
            _log.info("strata not available: %s", exc)
            self.signals.finished.emit(False, "Strata: offline")
        else:
            self.signals.finished.emit(True, format_strata_status(endpoint))


class MainWindow(QMainWindow):
    def __init__(
        self,
        service: CampaignService,
        config: Config,
        story_factory: Callable[[], StoryService] | None = None,
        conversations: ConversationService | None = None,
    ):
        super().__init__()
        self._service = service
        self._config = config
        self._pool = QThreadPool.globalInstance()
        self.setWindowTitle("Kai-RPG")
        self.resize(1100, 700)
        self._build_ui(story_factory, conversations)
        self.refresh_campaigns()

    # ---- UI construction ------------------------------------------------

    def _build_ui(
        self,
        story_factory: Callable[[], StoryService] | None,
        conversations: ConversationService | None,
    ) -> None:
        central = QWidget(self)
        layout = QHBoxLayout(central)

        left = QVBoxLayout()
        left.addWidget(QLabel("Campaigns"))
        self.campaign_list = QListWidget()
        self.campaign_list.currentItemChanged.connect(self._on_selection_changed)
        left.addWidget(self.campaign_list, stretch=1)

        buttons = QHBoxLayout()
        self.new_button = QPushButton("New")
        self.new_button.clicked.connect(self.new_campaign)
        self.rename_button = QPushButton("Rename")
        self.rename_button.clicked.connect(self.rename_campaign)
        self.delete_button = QPushButton("Delete")
        self.delete_button.clicked.connect(self.delete_campaign)
        for button in (self.new_button, self.rename_button, self.delete_button):
            buttons.addWidget(button)
        left.addLayout(buttons)

        left_panel = QWidget()
        left_panel.setLayout(left)
        left_panel.setFixedWidth(240)
        layout.addWidget(left_panel)

        if story_factory is not None and conversations is not None:
            self.story = StoryPane(
                story_factory, conversations, default_style=self._config.story.style
            )
            layout.addWidget(self.story, stretch=1)
        else:
            self.story = None

        self.setCentralWidget(central)

        self.status_label = QLabel("Strata: checking…")
        self.statusBar().addPermanentWidget(self.status_label)
        self.refresh_status_button = QPushButton("Re-check Strata")
        self.refresh_status_button.clicked.connect(self.check_strata)
        self.statusBar().addPermanentWidget(self.refresh_status_button)

    # ---- campaign list ---------------------------------------------------

    def refresh_campaigns(self, select_id: int | None = None) -> None:
        self.campaign_list.clear()
        for campaign in self._service.list():
            item = QListWidgetItem(campaign.name)
            item.setData(Qt.ItemDataRole.UserRole, campaign.id)
            self.campaign_list.addItem(item)
            if select_id is not None and campaign.id == select_id:
                self.campaign_list.setCurrentItem(item)

    def selected_id(self) -> int | None:
        item = self.campaign_list.currentItem()
        return int(item.data(Qt.ItemDataRole.UserRole)) if item else None

    def _on_selection_changed(self, current: QListWidgetItem | None, _previous) -> None:
        campaign_id = None
        if current is not None:
            try:
                self._service.get(int(current.data(Qt.ItemDataRole.UserRole)))
                campaign_id = int(current.data(Qt.ItemDataRole.UserRole))
            except CampaignError:
                campaign_id = None
        if self.story is not None:
            self.story.set_campaign(campaign_id)

    # ---- actions ----------------------------------------------------------

    def new_campaign(self) -> None:
        name, accepted = QInputDialog.getText(self, "New campaign", "Name:")
        if not accepted or not name.strip():
            return
        try:
            campaign = self._service.create(name)
        except CampaignError as exc:
            QMessageBox.warning(self, "Cannot create campaign", str(exc))
            return
        self.refresh_campaigns(select_id=campaign.id)

    def rename_campaign(self) -> None:
        campaign_id = self.selected_id()
        if campaign_id is None:
            return
        current = self._service.get(campaign_id)
        name, accepted = QInputDialog.getText(self, "Rename campaign", "Name:", text=current.name)
        if not accepted or not name.strip() or name.strip() == current.name:
            return
        try:
            self._service.rename(campaign_id, name)
        except CampaignError as exc:
            QMessageBox.warning(self, "Cannot rename campaign", str(exc))
            return
        self.refresh_campaigns(select_id=campaign_id)

    def delete_campaign(self) -> None:
        campaign_id = self.selected_id()
        if campaign_id is None:
            return
        current = self._service.get(campaign_id)
        answer = QMessageBox.question(
            self,
            "Delete campaign",
            f"Delete campaign {current.name!r}? This cannot be undone.",
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            self._service.delete(campaign_id)
        except CampaignError as exc:
            QMessageBox.warning(self, "Cannot delete campaign", str(exc))
            return
        self.refresh_campaigns()

    # ---- strata status -----------------------------------------------------

    def check_strata(self) -> None:
        self.status_label.setText("Strata: checking…")
        worker = _StatusWorker(self._config)
        worker.signals.finished.connect(self._on_status)
        self._pool.start(worker)

    @Slot(bool, str)
    def _on_status(self, ok: bool, message: str) -> None:
        self.status_label.setText(message)

"""Simulation dialog: story clock controls, manual tick, event review queue."""
from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timezone

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal, Slot
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ...ai.provider import Provider
from ...core.campaigns import CampaignService
from ...engines.memory.service import MemoryService
from ...engines.simulation.engine import SimulationError, is_due
from ...engines.simulation.service import (
    EventNotFound,
    SimConfigError,
    SimulationService,
    TickRunner,
)

_SimEventId = 0x0100  # Qt.UserRole


class _TickSignals(QObject):
    finished = Signal(bool, str)


class _TickWorker(QRunnable):
    def __init__(self, runner_factory: Callable[[], TickRunner], campaign_id: int,
                 max_tokens: int, on_done: Callable[[], None] | None = None):
        super().__init__()
        self._runner_factory = runner_factory
        self._campaign_id = campaign_id
        self._max_tokens = max_tokens
        self._on_done = on_done
        self.signals = _TickSignals()
        self.setAutoDelete(True)

    @Slot()
    def run(self) -> None:
        try:
            try:
                stored = self._runner_factory().tick(
                    self._campaign_id, max_tokens=self._max_tokens
                )
            except SimulationError as exc:
                self.signals.finished.emit(False, f"Tick failed: {exc}")
            else:
                self.signals.finished.emit(
                    True,
                    f"Tick done: {len(stored)} event(s) await review."
                    if stored else "Tick done: the world stayed quiet.",
                )
        finally:
            if self._on_done is not None:
                self._on_done()


class SimulationDialog(QDialog):
    def __init__(
        self,
        sims: SimulationService,
        campaigns: CampaignService,
        memories: MemoryService,
        campaign_id: int,
        runner_factory: Callable[[], TickRunner],
        max_output_tokens: int = 500,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self._sims = sims
        self._campaigns = campaigns
        self._memories = memories
        self._campaign_id = campaign_id
        self._runner_factory = runner_factory
        self._max_output_tokens = max_output_tokens
        self._pool = QThreadPool.globalInstance()
        self.setWindowTitle("Simulation")
        self.setMinimumSize(600, 520)
        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)

        clock_box = QGroupBox("Story clock")
        form = QVBoxLayout(clock_box)
        self.clock_label = QLabel("")
        form.addWidget(self.clock_label)
        row = QHBoxLayout()
        self.enabled_check = QCheckBox("Auto-tick this campaign")
        row.addWidget(self.enabled_check)
        row.addWidget(QLabel("tick ="))
        self.minutes_spin = QSpinBox()
        self.minutes_spin.setRange(1, 1440)
        self.minutes_spin.setSuffix(" story-min")
        row.addWidget(self.minutes_spin)
        row.addWidget(QLabel("every"))
        self.interval_spin = QSpinBox()
        self.interval_spin.setRange(30, 86400)
        self.interval_spin.setSuffix(" real-sec")
        row.addWidget(self.interval_spin)
        apply_button = QPushButton("Save")
        apply_button.clicked.connect(self.save_clock)
        row.addWidget(apply_button)
        row.addStretch(1)
        form.addLayout(row)
        start_row = QHBoxLayout()
        start_row.addWidget(QLabel("Set story time:"))
        self.story_time_input = QLineEdit()
        self.story_time_input.setPlaceholderText("2026-01-01T08:00")
        start_row.addWidget(self.story_time_input, stretch=1)
        time_button = QPushButton("Set")
        time_button.clicked.connect(self.set_story_time)
        start_row.addWidget(time_button)
        form.addLayout(start_row)
        layout.addWidget(clock_box)

        tick_row = QHBoxLayout()
        self.tick_button = QPushButton("Tick now")
        self.tick_button.clicked.connect(self.tick_now)
        tick_row.addWidget(self.tick_button)
        tick_row.addStretch(1)
        layout.addLayout(tick_row)

        layout.addWidget(QLabel("Proposed events — nothing becomes canon until you approve"))
        self.pending_list = QListWidget()
        self.pending_list.setMinimumHeight(120)
        layout.addWidget(self.pending_list)
        review = QHBoxLayout()
        self.approve_button = QPushButton("Approve into memory")
        self.approve_button.clicked.connect(self.approve_selected)
        self.reject_button = QPushButton("Reject")
        self.reject_button.clicked.connect(self.reject_selected)
        review.addWidget(self.approve_button)
        review.addWidget(self.reject_button)
        review.addStretch(1)
        layout.addLayout(review)

        layout.addWidget(QLabel("Recent ticks"))
        self.history_list = QListWidget()
        self.history_list.setMinimumHeight(90)
        layout.addWidget(self.history_list)

        self.status_label = QLabel("")
        layout.addWidget(self.status_label)

    # ---- clock ----------------------------------------------------------------

    def save_clock(self) -> None:
        try:
            self._sims.configure(
                self._campaign_id,
                tick_minutes=self.minutes_spin.value(),
                tick_interval_seconds=self.interval_spin.value(),
                enabled=self.enabled_check.isChecked(),
            )
        except (SimConfigError, SimulationError) as exc:
            QMessageBox.warning(self, "Cannot save clock", str(exc))
            return
        self.refresh()

    def set_story_time(self) -> None:
        try:
            self._sims.configure(self._campaign_id,
                                 story_time=self.story_time_input.text().strip())
        except SimulationError as exc:
            QMessageBox.warning(self, "Bad story time", str(exc))
            return
        self.story_time_input.clear()
        self.refresh()

    # ---- tick -------------------------------------------------------------------

    def tick_now(self) -> None:
        self.tick_button.setEnabled(False)
        self.status_label.setText("Ticking… (queued behind the story turn)")
        worker = _TickWorker(self._runner_factory, self._campaign_id,
                             self._max_output_tokens)
        worker.signals.finished.connect(self._on_tick)
        self._pool.start(worker)

    @Slot(bool, str)
    def _on_tick(self, ok: bool, message: str) -> None:
        self.tick_button.setEnabled(True)
        self.status_label.setText(message)
        self.refresh()

    # ---- review -----------------------------------------------------------------

    def approve_selected(self) -> None:
        event_id = self._selected_pending_id()
        if event_id is None:
            return
        try:
            memory_id = self._sims.approve(event_id)
        except (EventNotFound, SimulationError) as exc:
            QMessageBox.warning(self, "Cannot approve", str(exc))
            return
        self.status_label.setText(f"Approved as memory #{memory_id}.")
        self.refresh()

    def reject_selected(self) -> None:
        event_id = self._selected_pending_id()
        if event_id is None:
            return
        try:
            self._sims.reject(event_id)
        except SimulationError as exc:
            QMessageBox.warning(self, "Cannot reject", str(exc))
            return
        self.refresh()

    def _selected_pending_id(self) -> int | None:
        item = self.pending_list.currentItem()
        return int(item.data(_SimEventId)) if item else None

    # ---- render -------------------------------------------------------------------

    def refresh(self) -> None:
        clock = self._sims.clock(self._campaign_id)
        due = "due" if is_due(clock, _now_utc()) else "not due"
        self.clock_label.setText(
            f"Story time {clock['story_time']} · tick #{clock['tick_count']} · {due}"
        )
        self.enabled_check.setChecked(bool(clock["enabled"]))
        self.minutes_spin.setValue(int(clock["tick_minutes"]))
        self.interval_spin.setValue(int(clock["tick_interval_seconds"]))

        self.pending_list.clear()
        for row in self._sims.pending(self._campaign_id):
            item = QListWidgetItem(f"[tick {row['tick']}] {row['text']} "
                                   f"(importance {row['importance']})")
            item.setData(_SimEventId, row["id"])
            self.pending_list.addItem(item)

        self.history_list.clear()
        for row in self._sims.history(self._campaign_id, limit=15):
            if row["status"] == "pending":
                continue
            self.history_list.addItem(
                f"[{row['status']}] [tick {row['tick']}] {row['text']}"
            )


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)

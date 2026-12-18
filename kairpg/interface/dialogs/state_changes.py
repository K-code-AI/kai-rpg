"""State-change review dialog: pending suggestions, Apply / Reject, manual add.

Applying here is the ONLY path that mutates stats/inventory from suggestions,
and it delegates every mutation to MechanicsService (re-validated).
"""
from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal, Slot
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ...ai.provider import Provider
from ...core.story import ConversationService
from ...engines.character.service import CharacterService
from ...engines.mechanics.changes import (
    Change,
    StateChangeError,
    StateChangeService,
)
from ...engines.mechanics.service import MechanicsError
from ...engines.mechanics.suggest import StateChangeSuggester

OP_OPTIONS = ("stat_set", "stat_delta", "item_add", "item_remove", "item_quantity")
_RoleChangeId = 0x0100  # Qt.UserRole


class _SuggestSignals(QObject):
    finished = Signal(bool, str)


class _SuggestWorker(QRunnable):
    def __init__(self, suggester, campaign_id, history, cast_names):
        super().__init__()
        self._suggester = suggester
        self._campaign_id = campaign_id
        self._history = history
        self._cast_names = cast_names
        self.signals = _SuggestSignals()
        self.setAutoDelete(True)

    @Slot()
    def run(self) -> None:
        try:
            stored = self._suggester.suggest(
                self._campaign_id, self._history, self._cast_names
            )
        except StateChangeError as exc:
            self.signals.finished.emit(False, f"Suggestion failed: {exc}")
        else:
            self.signals.finished.emit(
                True,
                f"{len(stored)} new suggestion(s) await review."
                if stored else "No mechanical changes suggested.",
            )


class StateChangeDialog(QDialog):
    def __init__(
        self,
        changes: StateChangeService,
        characters: CharacterService,
        conversations: ConversationService,
        campaign_id: int,
        provider_factory: Callable[[], Provider],
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self._changes = changes
        self._characters = characters
        self._conversations = conversations
        self._campaign_id = campaign_id
        self._provider_factory = provider_factory
        self._pool = QThreadPool.globalInstance()
        self.setWindowTitle("State changes")
        self.setMinimumSize(560, 480)
        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)

        layout.addWidget(QLabel("Suggested changes — Apply only after checking them"))
        self.pending_list = QListWidget()
        self.pending_list.setMinimumHeight(140)
        layout.addWidget(self.pending_list)
        buttons = QHBoxLayout()
        self.suggest_button = QPushButton("Ask the AI")
        self.suggest_button.clicked.connect(self.suggest_now)
        self.apply_button = QPushButton("Apply")
        self.apply_button.clicked.connect(self.apply_selected)
        self.reject_button = QPushButton("Reject")
        self.reject_button.clicked.connect(self.reject_selected)
        buttons.addWidget(self.suggest_button)
        buttons.addStretch(1)
        buttons.addWidget(self.apply_button)
        buttons.addWidget(self.reject_button)
        layout.addLayout(buttons)

        manual_box = QHBoxLayout()
        manual_box.addWidget(QLabel("Manual:"))
        self.op_combo = QComboBox()
        self.op_combo.addItems(OP_OPTIONS)
        self.target_combo = QComboBox()
        self.target_combo.addItem("(none)")
        for character in self._characters.cast_for(self._campaign_id):
            self.target_combo.addItem(character.name, character.id)
        self.key_input = QLineEdit()
        self.key_input.setPlaceholderText("stat key / item name")
        self.amount_input = QLineEdit()
        self.amount_input.setPlaceholderText("amount")
        self.amount_input.setFixedWidth(64)
        add_button = QPushButton("Queue")
        add_button.clicked.connect(self.queue_manual)
        for widget in (self.op_combo, self.target_combo, self.key_input,
                       self.amount_input, add_button):
            manual_box.addWidget(widget)
        layout.addLayout(manual_box)

        self.status_label = QLabel("")
        layout.addWidget(self.status_label)

    def refresh(self) -> None:
        self.pending_list.clear()
        for row in self._changes.pending(self._campaign_id):
            change = Change.model_validate_json(row["payload"])
            tag = "AI" if row["source"] == "suggestion" else "you"
            item = QListWidgetItem(f"[{tag}] {change.describe()}")
            item.setData(_RoleChangeId, row["id"])
            self.pending_list.addItem(item)

    def _selected_id(self) -> int | None:
        item = self.pending_list.currentItem()
        return int(item.data(_RoleChangeId)) if item else None

    def apply_selected(self) -> None:
        change_id = self._selected_id()
        if change_id is None:
            return
        try:
            applied = self._changes.apply_pending(change_id)
        except (MechanicsError, StateChangeError) as exc:
            QMessageBox.warning(self, "Cannot apply", str(exc))
            return
        self.status_label.setText(f"Applied: {applied.describe()}")
        self.refresh()

    def reject_selected(self) -> None:
        change_id = self._selected_id()
        if change_id is None:
            return
        try:
            self._changes.reject(change_id)
        except StateChangeError as exc:
            QMessageBox.warning(self, "Cannot reject", str(exc))
            return
        self.refresh()

    def queue_manual(self) -> None:
        amount_text = self.amount_input.text().strip()
        try:
            amount = int(amount_text) if amount_text else 0
        except ValueError:
            QMessageBox.warning(self, "Bad amount", "Amount must be an integer.")
            return
        change = Change(
            op=self.op_combo.currentText(),
            target=str(self.target_combo.currentText()),
            key=self.key_input.text().strip().lower(),
            amount=amount,
        )
        try:
            self._changes.propose(self._campaign_id, change, source="manual")
        except StateChangeError as exc:
            QMessageBox.warning(self, "Cannot queue", str(exc))
            return
        self.key_input.clear()
        self.amount_input.clear()
        self.refresh()

    def suggest_now(self) -> None:
        conversation = self._conversations.ensure_for_campaign(self._campaign_id)
        history = self._conversations.history(conversation.id)[-8:]
        if not history:
            self.status_label.setText("Play a few turns first — nothing to analyze.")
            return
        self.suggest_button.setEnabled(False)
        self.status_label.setText("Asking the model… (queued behind the story turn)")
        suggester = StateChangeSuggester(self._provider_factory(), self._changes)
        cast_names = [c.name for c in self._characters.cast_for(self._campaign_id)]
        worker = _SuggestWorker(suggester, self._campaign_id, history, cast_names)
        worker.signals.finished.connect(self._on_suggested)
        self._pool.start(worker)

    @Slot(bool, str)
    def _on_suggested(self, ok: bool, message: str) -> None:
        self.suggest_button.setEnabled(True)
        self.status_label.setText(message)
        self.refresh()

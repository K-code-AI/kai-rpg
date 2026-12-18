"""Memory review dialog: the human gate for AI-suggested memories.

Pending suggestions come from extraction (model) and become canon only when
accepted here. Manual memories are added as accepted directly — the user is
the authority. Extraction runs on a worker; the dialog never blocks.
"""
from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal, Slot
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QGroupBox,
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
from ...engines.memory.extraction import ExtractionError, MemoryExtractor
from ...engines.memory.model import Memory
from ...engines.memory.service import MemoryError, MemoryService

QtUserRoleMemoryId = 0x0100  # Qt.ItemDataRole.UserRole


class _ExtractSignals(QObject):
    finished = Signal(bool, str)


class _ExtractWorker(QRunnable):
    def __init__(self, extractor: MemoryExtractor, campaign_id: int,
                 history: list[dict], cast, max_memories: int):
        super().__init__()
        self._extractor = extractor
        self._campaign_id = campaign_id
        self._history = history
        self._cast = cast
        self._max_memories = max_memories
        self.signals = _ExtractSignals()
        self.setAutoDelete(True)

    @Slot()
    def run(self) -> None:
        try:
            stored = self._extractor.extract(
                self._campaign_id, self._history, self._cast,
                max_memories=self._max_memories,
            )
        except ExtractionError as exc:
            self.signals.finished.emit(False, f"Extraction failed: {exc}")
        else:
            self.signals.finished.emit(
                True,
                f"{len(stored)} new suggestion(s) await review."
                if stored else "No new memories suggested.",
            )


class MemoriesDialog(QDialog):
    def __init__(
        self,
        memories: MemoryService,
        characters: CharacterService,
        conversations: ConversationService,
        campaign_id: int,
        provider_factory: Callable[[], Provider],
        *,
        extract_turns: int = 8,
        extract_max_memories: int = 6,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self._memories = memories
        self._characters = characters
        self._conversations = conversations
        self._campaign_id = campaign_id
        self._provider_factory = provider_factory
        self._extract_turns = extract_turns
        self._extract_max_memories = extract_max_memories
        self._pool = QThreadPool.globalInstance()
        self.setWindowTitle("Memories")
        self.setMinimumSize(560, 520)
        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)

        pending_box = QGroupBox("Suggested by the AI — your decision")
        pending_layout = QVBoxLayout(pending_box)
        self.pending_list = QListWidget()
        self.pending_list.setMinimumHeight(120)
        pending_layout.addWidget(self.pending_list)
        pending_buttons = QHBoxLayout()
        self.accept_button = QPushButton("Accept")
        self.accept_button.clicked.connect(lambda: self._resolve(True))
        self.reject_button = QPushButton("Reject")
        self.reject_button.clicked.connect(lambda: self._resolve(False))
        self.extract_button = QPushButton("Extract suggestions")
        self.extract_button.clicked.connect(self.extract_now)
        pending_buttons.addWidget(self.extract_button)
        pending_buttons.addStretch(1)
        pending_buttons.addWidget(self.accept_button)
        pending_buttons.addWidget(self.reject_button)
        pending_layout.addLayout(pending_buttons)
        layout.addWidget(pending_box)

        canon_box = QGroupBox("Canon (accepted)")
        canon_layout = QVBoxLayout(canon_box)
        self.canon_list = QListWidget()
        canon_layout.addWidget(self.canon_list)
        canon_buttons = QHBoxLayout()
        self.pin_button = QPushButton("Pin / Unpin")
        self.pin_button.clicked.connect(self.toggle_pin)
        self.delete_button = QPushButton("Delete")
        self.delete_button.clicked.connect(self.delete_canon)
        canon_buttons.addWidget(self.pin_button)
        canon_buttons.addWidget(self.delete_button)
        canon_buttons.addStretch(1)
        canon_layout.addLayout(canon_buttons)
        layout.addWidget(canon_box, stretch=1)

        add_row = QHBoxLayout()
        self.scope_combo = QComboBox()
        self.scope_combo.addItem("Campaign-wide")
        for character in self._characters.cast_for(self._campaign_id):
            self.scope_combo.addItem(character.name, character.id)
        self.importance_combo = QComboBox()
        for level in range(1, 6):
            self.importance_combo.addItem(str(level), level)
        self.importance_combo.setCurrentIndex(2)
        self.content_input = QLineEdit()
        self.content_input.setPlaceholderText("Remember this…")
        self.add_button = QPushButton("Add")
        self.add_button.clicked.connect(self.add_manual)
        add_row.addWidget(self.scope_combo)
        add_row.addWidget(self.importance_combo)
        add_row.addWidget(self.content_input, stretch=1)
        add_row.addWidget(self.add_button)
        layout.addLayout(add_row)

        self.status_label = QLabel("")
        layout.addWidget(self.status_label)

    # ---- refresh ------------------------------------------------------------

    def refresh(self) -> None:
        self.pending_list.clear()
        for memory in self._memories.pending(self._campaign_id):
            item = QListWidgetItem(self._label(memory))
            item.setData(QtUserRoleMemoryId, memory.id)
            self.pending_list.addItem(item)
        self.canon_list.clear()
        for memory in self._memories.list(self._campaign_id, status="accepted"):
            item = QListWidgetItem(self._label(memory))
            item.setData(QtUserRoleMemoryId, memory.id)
            self.canon_list.addItem(item)

    @staticmethod
    def _label(memory: Memory) -> str:
        marks = "★ " if memory.pinned else ""
        scope = "campaign" if memory.character_id is None else f"char#{memory.character_id}"
        return f"{marks}[{memory.kind}/{scope}] {memory.content}"

    def _selected_id(self, widget: QListWidget) -> int | None:
        item = widget.currentItem()
        return int(item.data(QtUserRoleMemoryId)) if item else None

    # ---- actions --------------------------------------------------------------

    def _resolve(self, accept: bool) -> None:
        memory_id = self._selected_id(self.pending_list)
        if memory_id is None:
            return
        try:
            self._memories.resolve(memory_id, accept=accept)
        except MemoryError as exc:
            QMessageBox.warning(self, "Cannot resolve memory", str(exc))
            return
        self.refresh()

    def toggle_pin(self) -> None:
        memory_id = self._selected_id(self.canon_list)
        if memory_id is None:
            return
        current = self._memories.get(memory_id)
        self._memories.pin(memory_id, not current.pinned)
        self.refresh()

    def delete_canon(self) -> None:
        memory_id = self._selected_id(self.canon_list)
        if memory_id is None:
            return
        self._memories.remove(memory_id)
        self.refresh()

    def add_manual(self) -> None:
        content = self.content_input.text().strip()
        if not content:
            return
        character_id = self.scope_combo.currentData()
        try:
            self._memories.add(
                self._campaign_id, content,
                character_id=character_id,
                importance=int(self.importance_combo.currentData()),
            )
        except MemoryError as exc:
            QMessageBox.warning(self, "Cannot add memory", str(exc))
            return
        self.content_input.clear()
        self.refresh()

    def extract_now(self) -> None:
        conversation = self._conversations.ensure_for_campaign(self._campaign_id)
        history = self._conversations.history(conversation.id)[-self._extract_turns:]
        if not history:
            self.status_label.setText("Nothing to extract yet — play a few turns first.")
            return
        self.extract_button.setEnabled(False)
        self.status_label.setText("Extracting… (queued behind the story turn)")
        extractor = MemoryExtractor(self._provider_factory(), self._memories)
        worker = _ExtractWorker(
            extractor, self._campaign_id, history,
            self._characters.cast_for(self._campaign_id),
            self._extract_max_memories,
        )
        worker.signals.finished.connect(self._on_extracted)
        self._pool.start(worker)

    @Slot(bool, str)
    def _on_extracted(self, ok: bool, message: str) -> None:
        self.extract_button.setEnabled(True)
        self.status_label.setText(message)
        self.refresh()

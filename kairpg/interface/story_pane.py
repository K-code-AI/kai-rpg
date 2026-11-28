"""Story pane: message view, streamed generation, style picker, Stop.

The pane owns no business logic — it consumes `StoryService.run_turn` events
from a background worker. Rules it does enforce:
- the UI never blocks on the provider (worker on QThreadPool);
- Stop sets a cancel event; the worker closes the stream and nothing commits;
- the player's text is restored on cancel/failure so a retry is one click away.
"""
from __future__ import annotations

import threading
from collections.abc import Callable

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, Signal, Slot
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from ..core.story import (
    StoryDelta,
    StoryService,
    TurnCancelled,
    TurnCommitted,
)
from ..engines.mechanics.dice import DiceError
from ..engines.narrative.styles import STYLES
from ..logging_setup import get_logger

_log = get_logger("interface.story_pane")


def render_history(messages: list[dict]) -> str:
    """Plain-text transcript: player lines marked, narration as-is."""
    parts: list[str] = []
    for message in messages:
        content = str(message.get("content", ""))
        if message.get("role") == "user":
            parts.append(f"» {content}\n")
        elif message.get("role") == "assistant":
            parts.append(f"{content}\n")
    return "\n".join(parts)


class _GenerationSignals(QObject):
    delta = Signal(str)
    committed = Signal(str)
    cancelled = Signal()
    failed = Signal(str)


class _GenerationWorker(QRunnable):
    def __init__(
        self,
        story_factory: Callable[[], StoryService],
        campaign_id: int,
        text: str,
        style_id: str,
        cancel: threading.Event,
        turn_slot=None,
    ):
        super().__init__()
        self._story_factory = story_factory
        self._campaign_id = campaign_id
        self._text = text
        self._style_id = style_id
        self._cancel = cancel
        self._turn_slot = turn_slot
        self.signals = _GenerationSignals()
        self.setAutoDelete(True)

    @Slot()
    def run(self) -> None:
        if self._turn_slot is not None:
            self._turn_slot.acquire()  # interactive turns always get Strata first
        try:
            service = self._story_factory()  # fresh provider: picks up model switches
            for event in service.run_turn(
                self._campaign_id, self._text, self._style_id, cancel=self._cancel
            ):
                if isinstance(event, StoryDelta):
                    self.signals.delta.emit(event.text)
                elif isinstance(event, TurnCommitted):
                    self.signals.committed.emit(event.text)
                elif isinstance(event, TurnCancelled):
                    self.signals.cancelled.emit()
        except Exception as exc:  # surfaced to the user as a banner
            _log.exception("story turn failed")
            self.signals.failed.emit(str(exc) or exc.__class__.__name__)
        finally:
            if self._turn_slot is not None:
                self._turn_slot.release()


class StoryPane(QWidget):
    def __init__(
        self,
        story_factory: Callable[[], StoryService],
        conversations,  # ConversationService
        default_style: str = "novel",
        dice_service=None,  # DiceService | None
        turn_slot=None,     # shared TurnSlot; story turns acquire it during generation
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self._story_factory = story_factory
        self._conversations = conversations
        self._dice = dice_service
        self._turn_slot = turn_slot
        self._pool = QThreadPool.globalInstance()
        self._campaign_id: int | None = None
        self._conversation_id: int | None = None
        self._cancel: threading.Event | None = None
        self._generating = False
        self._last_text = ""
        self._build_ui(default_style)

    # ---- UI ---------------------------------------------------------------

    def _build_ui(self, default_style: str) -> None:
        layout = QVBoxLayout(self)

        self.view = QTextEdit()
        self.view.setReadOnly(True)
        self.view.setLineWrapMode(QTextEdit.LineWrapMode.WidgetWidth)
        layout.addWidget(self.view, stretch=1)

        self.error_banner = QLabel("")
        self.error_banner.setWordWrap(True)
        self.error_banner.setStyleSheet(
            "background:#5a1e1e; color:#f4d4d4; padding:6px; border-radius:4px;"
        )
        self.error_banner.setVisible(False)
        layout.addWidget(self.error_banner)

        controls = QHBoxLayout()
        self.style_combo = QComboBox()
        for style in STYLES.values():
            self.style_combo.addItem(style.name, style.id)
        index = self.style_combo.findData(default_style)
        self.style_combo.setCurrentIndex(max(index, 0))
        controls.addWidget(self.style_combo)
        controls.addStretch(1)
        self.stop_button = QPushButton("Stop")
        self.stop_button.setEnabled(False)
        self.stop_button.clicked.connect(self.stop_generation)
        controls.addWidget(self.stop_button)
        self.send_button = QPushButton("Send")
        self.send_button.clicked.connect(self.send_message)
        controls.addWidget(self.send_button)
        layout.addLayout(controls)

        self.input = QPlainTextEdit()
        self.input.setPlaceholderText("What do you do? (Ctrl+Enter to send)")
        self.input.setFixedHeight(64)
        layout.addWidget(self.input)
        self._send_shortcut = QShortcut(QKeySequence("Ctrl+Return"), self)
        self._send_shortcut.activated.connect(self.send_message)

        if self._dice is not None:
            dice_row = QHBoxLayout()
            self.dice_input = QLineEdit()
            self.dice_input.setPlaceholderText("Roll dice — e.g. 1d20+5, 4d6kh3")
            self.dice_input.returnPressed.connect(self.roll_dice)
            self.roll_button = QPushButton("Roll")
            self.roll_button.clicked.connect(self.roll_dice)
            self.dice_log_button = QPushButton("Log")
            self.dice_log_button.setToolTip("Recent rolls")
            self.dice_log_button.clicked.connect(self.show_dice_history)
            self.dice_result = QLabel("")
            self.dice_result.setStyleSheet("color:#9fd09f; padding-left:8px;")
            dice_row.addWidget(self.dice_input, stretch=1)
            dice_row.addWidget(self.roll_button)
            dice_row.addWidget(self.dice_log_button)
            dice_row.addWidget(self.dice_result, stretch=1)
            layout.addLayout(dice_row)
        else:
            self.dice_input = None

    # ---- dice ----------------------------------------------------------------

    def build_dice_history_menu(self) -> QMenu:
        """Menu construction split from exec() so it is testable offscreen."""
        menu = QMenu(self)
        rows = self._dice.history(self._campaign_id, limit=20)
        if not rows:
            empty = menu.addAction("No rolls yet")
            empty.setEnabled(False)
        for row in rows:
            reason = f"  ({row['reason']})" if row["reason"] else ""
            action = menu.addAction(f"{row['expression']} → {row['total']}{reason}")
            action.setEnabled(False)
        return menu

    def show_dice_history(self) -> None:
        if self._dice is None or self._campaign_id is None:
            return
        menu = self.build_dice_history_menu()
        menu.exec(self.dice_log_button.mapToGlobal(
            self.dice_log_button.rect().bottomLeft()))

    def roll_dice(self) -> None:
        if self._dice is None or self._campaign_id is None:
            return
        expression = self.dice_input.text().strip()
        if not expression:
            return
        try:
            result = self._dice.roll(self._campaign_id, expression, reason="ui roll")
        except DiceError as exc:
            self.dice_result.setStyleSheet("color:#e08080; padding-left:8px;")
            self.dice_result.setText(str(exc))
            return
        self.dice_result.setStyleSheet("color:#9fd09f; padding-left:8px;")
        self.dice_result.setText(result.describe())
        self.dice_input.clear()

    # ---- campaign binding ---------------------------------------------------

    def set_campaign(self, campaign_id: int | None) -> None:
        if self._generating:
            self.stop_generation()
        self._campaign_id = campaign_id
        self._conversation_id = None
        self.view.clear()
        self.error_banner.setVisible(False)
        enabled = campaign_id is not None
        self.send_button.setEnabled(enabled)
        if campaign_id is not None:
            # show existing history immediately, jumping to the latest turn
            self._conversation_id = self._conversations.ensure_for_campaign(
                campaign_id).id
            self.reload_history(scroll_to_end=True)
        self.input.setEnabled(enabled)

    def _at_bottom(self) -> bool:
        scrollbar = self.view.verticalScrollBar()
        return scrollbar.value() >= scrollbar.maximum() - 4

    def reload_history(self, scroll_to_end: bool | None = None) -> None:
        if self._conversation_id is None:
            return
        was_at_bottom = self._at_bottom()
        self.view.setPlainText(render_history(self._conversations.history(self._conversation_id)))
        if scroll_to_end or was_at_bottom:
            scrollbar = self.view.verticalScrollBar()
            scrollbar.setValue(scrollbar.maximum())

    def _ensure_conversation(self) -> int:
        assert self._campaign_id is not None
        if self._conversation_id is None:
            self._conversation_id = self._conversations.ensure_for_campaign(
                self._campaign_id
            ).id
        return self._conversation_id

    # ---- actions --------------------------------------------------------------

    def send_message(self) -> None:
        if self._generating or self._campaign_id is None:
            return
        text = self.input.toPlainText().strip()
        if not text:
            return
        self._last_text = text
        self._ensure_conversation()
        self.reload_history()  # committed state before streaming
        self.error_banner.setVisible(False)
        self.input.clear()

        self._cancel = threading.Event()
        self._set_generating(True)
        worker = _GenerationWorker(
            self._story_factory, self._campaign_id, text,
            str(self.style_combo.currentData()), self._cancel,
            turn_slot=self._turn_slot,
        )
        worker.signals.delta.connect(self._on_delta)
        worker.signals.committed.connect(self._on_committed)
        worker.signals.cancelled.connect(self._on_cancelled)
        worker.signals.failed.connect(self._on_failed)
        self._pool.start(worker)

    def stop_generation(self) -> None:
        if self._cancel is not None:
            self._cancel.set()

    # ---- worker signals (UI thread) --------------------------------------------

    @Slot(str)
    def _on_delta(self, text: str) -> None:
        # only follow the stream while the reader is already at the bottom —
        # scrolling up to re-read must never be yanked back
        follow = self._at_bottom()
        cursor = self.view.textCursor()
        cursor.movePosition(cursor.MoveOperation.End)
        self.view.insertPlainText(text)
        if follow:
            scrollbar = self.view.verticalScrollBar()
            scrollbar.setValue(scrollbar.maximum())

    @Slot(str)
    def _on_committed(self, _text: str) -> None:
        self.reload_history()          # content first, then idle: observers of
        self._set_generating(False)    # the idle state see a consistent view

    @Slot()
    def _on_cancelled(self) -> None:
        self.input.setPlainText(self._last_text)  # retry in one Enter
        self.reload_history()  # drops the partial staged text
        self._set_generating(False)

    @Slot(str)
    def _on_failed(self, message: str) -> None:
        if not self.input.toPlainText().strip() and self._last_text:
            self.input.setPlainText(self._last_text)
        self.error_banner.setText(f"Generation failed: {message}")
        self.error_banner.setVisible(True)
        self.reload_history()  # drops any partial staged text
        self._set_generating(False)

    def _set_generating(self, generating: bool) -> None:
        self._generating = generating
        self.send_button.setEnabled(not generating and self._campaign_id is not None)
        self.stop_button.setEnabled(generating)

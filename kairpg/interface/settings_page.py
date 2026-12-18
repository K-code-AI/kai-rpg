"""Settings page: the reader's control room.

Per-element typography (player, dialogue, narration, system), canvas
colors, spacing and line height, alignment, UI scaling, dialogue
formatting and separation, auto-scroll — with a live sample so changes
are visible before saving. Saving persists the StoryStyle and hands it
to the window (app scale/colors + story re-render).
"""
from __future__ import annotations

from typing import Callable

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFontComboBox,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QColorDialog,
    QSpinBox,
    QDoubleSpinBox,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from .scroll import scrollable
from .story_style import StoryStyle

_SAMPLE = [
    {"role": "user", "content": "I light the lantern and step through the door."},
    {"role": "assistant",
     "content": ("The room smells of salt and old rope. Something shifts in "
                 "the dark. “You shouldn't be here,” says a voice, low and "
                 "tired. “But since you are — keep the light steady.” "
                 "The lantern gutters, then holds.")},
    {"role": "system", "content": "Roll 1d20+5 → 17 (steady hands)."},
]


class ColorSwatch(QPushButton):
    from PySide6.QtCore import Signal
    changed = Signal()

    def __init__(self, value: str, allow_theme: bool = True):
        super().__init__()
        self._value = value
        self.setFixedSize(56, 22)
        self.clicked.connect(self._pick)
        self._refresh()

    def _pick(self) -> None:
        initial = QColor(self._value) if self._value else QColor("#888888")
        chosen = QColorDialog.getColor(initial, self, "Choose colour")
        if chosen.isValid():
            self._value = chosen.name()
            self._refresh()
            self.changed.emit()

    def value(self) -> str:
        return self._value

    def set_value(self, value: str) -> None:
        self._value = value
        self._refresh()

    def _refresh(self) -> None:
        label = "theme" if not self._value else ""
        color = self._value or "#6b7280"
        self.setText(label)
        self.setStyleSheet(
            f"background:{color}; color:"
            f"{'#000' if QColor(color).lightness() > 128 else '#fff'};"
            "border:1px solid #555;")


class SettingsPage(QWidget):
    def __init__(self, on_save: Callable[[StoryStyle], None]):
        super().__init__()
        self._on_save = on_save
        root = QHBoxLayout(self)

        left = QVBoxLayout()
        left_host = QWidget()
        left_host.setLayout(left)
        form_host = QVBoxLayout()
        root.addWidget(scrollable(left_host), stretch=3)
        root.addLayout(form_host, stretch=2)

        # ---- text elements ----------------------------------------------------
        elements = QGroupBox("Text elements")
        grid = QGridLayout()
        grid.addWidget(QLabel(""), 0, 0)
        for col, text in enumerate(("Family", "Size", "B", "I", "Colour")):
            grid.addWidget(QLabel(text), 0, col + 1)
        self._element_rows: dict[str, dict] = {}
        for row, (key, label) in enumerate(
                (("player", "Player lines"), ("dialogue", "NPC dialogue"),
                 ("narration", "Narration"), ("system", "System messages")),
                start=1):
            grid.addWidget(QLabel(label), row, 0)
            family = QFontComboBox()
            size = QSpinBox()
            size.setRange(8, 24)
            bold = QCheckBox()
            italic = QCheckBox()
            color = ColorSwatch("")
            grid.addWidget(family, row, 1)
            grid.addWidget(size, row, 2)
            grid.addWidget(bold, row, 3)
            grid.addWidget(italic, row, 4)
            grid.addWidget(color, row, 5)
            self._element_rows[key] = {"family": family, "size": size,
                                       "bold": bold, "italic": italic,
                                       "color": color}
        elements.setLayout(grid)
        left.addWidget(elements)

        canvas = QGroupBox("Canvas")
        canvas_form = QFormLayout()
        self.background_swatch = ColorSwatch("")
        bg_row = QHBoxLayout()
        bg_row.addWidget(self.background_swatch)
        bg_theme = QPushButton("use theme")
        bg_theme.clicked.connect(lambda: self.background_swatch.set_value(""))
        bg_row.addWidget(bg_theme)
        self.accent_swatch = ColorSwatch("")
        accent_row = QHBoxLayout()
        accent_row.addWidget(self.accent_swatch)
        accent_theme = QPushButton("use theme")
        accent_theme.clicked.connect(lambda: self.accent_swatch.set_value(""))
        accent_row.addWidget(accent_theme)
        canvas_form.addRow("Background", bg_row)
        canvas_form.addRow("Accent", accent_row)
        self.spacing_spin = QSpinBox()
        self.spacing_spin.setRange(0, 40)
        self.spacing_spin.setSuffix(" px")
        self.line_spin = QSpinBox()
        self.line_spin.setRange(100, 240)
        self.line_spin.setSuffix(" %")
        self.alignment_combo = QComboBox()
        self.alignment_combo.addItems(["left", "center", "justify"])
        self.scale_spin = QDoubleSpinBox()
        self.scale_spin.setRange(0.75, 2.0)
        self.scale_spin.setSingleStep(0.05)
        canvas_form.addRow("Paragraph spacing", self.spacing_spin)
        canvas_form.addRow("Line height", self.line_spin)
        canvas_form.addRow("Message alignment", self.alignment_combo)
        canvas_form.addRow("UI scaling", self.scale_spin)
        canvas.setLayout(canvas_form)
        left.addWidget(canvas)

        behaviour = QGroupBox("Reading behaviour")
        behaviour_form = QVBoxLayout()
        self.style_dialogue_check = QCheckBox(
            "Style quoted dialogue (“…”) with the dialogue font")
        self.separate_dialogue_check = QCheckBox(
            "Separate dialogue and narration onto their own lines")
        self.auto_scroll_check = QCheckBox(
            "Auto-scroll to follow new text (when already at the bottom)")
        for check in (self.style_dialogue_check,
                      self.separate_dialogue_check, self.auto_scroll_check):
            check.toggled.connect(self._refresh_preview)
        behaviour_form.addWidget(self.style_dialogue_check)
        behaviour_form.addWidget(self.separate_dialogue_check)
        behaviour_form.addWidget(self.auto_scroll_check)
        behaviour.setLayout(behaviour_form)
        left.addWidget(behaviour)
        left.addStretch(1)

        # ---- right: preview + save ------------------------------------------------
        preview_box = QVBoxLayout()
        preview_box.addWidget(QLabel("<b>Preview</b>"))
        self.preview = QTextEdit()
        self.preview.setReadOnly(True)
        preview_box.addWidget(self.preview, stretch=1)
        buttons = QHBoxLayout()
        self.save_button = QPushButton("Save settings")
        self.save_button.clicked.connect(self._save)
        back = QPushButton("Back")
        back.clicked.connect(lambda: self._on_back())
        buttons.addWidget(self.save_button)
        buttons.addWidget(back)
        preview_box.addLayout(buttons)
        root.addLayout(preview_box, stretch=3)

        self._on_back: Callable[[], None] = lambda: None
        for row in self._element_rows.values():
            row["size"].valueChanged.connect(self._refresh_preview)
            row["bold"].toggled.connect(self._refresh_preview)
            row["italic"].toggled.connect(self._refresh_preview)
            row["family"].currentFontChanged.connect(self._refresh_preview)
        self.spacing_spin.valueChanged.connect(self._refresh_preview)
        self.line_spin.valueChanged.connect(self._refresh_preview)
        self.alignment_combo.currentTextChanged.connect(self._refresh_preview)
        self.load_from(StoryStyle.load())

    # ---- model <-> controls ---------------------------------------------------------

    def load_from(self, style: StoryStyle) -> None:
        for key, row in self._element_rows.items():
            family = getattr(style, f"{key}_family")
            font = QFont(family if family else
                         QApplication_font_family())
            row["family"].setCurrentFont(font)
            row["family"].setProperty("custom", bool(family))
            row["size"].setValue(getattr(style, f"{key}_size"))
            row["bold"].setChecked(getattr(style, f"{key}_bold"))
            row["italic"].setChecked(getattr(style, f"{key}_italic"))
            row["color"].set_value(getattr(style, f"{key}_color"))
        self.background_swatch.set_value(style.background)
        self.accent_swatch.set_value(style.accent)
        self.spacing_spin.setValue(style.paragraph_spacing)
        self.line_spin.setValue(style.line_height)
        self.alignment_combo.setCurrentText(style.alignment)
        self.scale_spin.setValue(style.ui_scale)
        self.style_dialogue_check.setChecked(style.style_dialogue)
        self.separate_dialogue_check.setChecked(style.separate_dialogue)
        self.auto_scroll_check.setChecked(style.auto_scroll)
        self._refresh_preview()

    def collect(self) -> StoryStyle:
        style = StoryStyle()
        for key, row in self._element_rows.items():
            font = row["family"].currentFont()
            setattr(style, f"{key}_family", font.family())
            setattr(style, f"{key}_size", row["size"].value())
            setattr(style, f"{key}_bold", row["bold"].isChecked())
            setattr(style, f"{key}_italic", row["italic"].isChecked())
            setattr(style, f"{key}_color", row["color"].value())
        style.background = self.background_swatch.value()
        style.accent = self.accent_swatch.value()
        style.paragraph_spacing = self.spacing_spin.value()
        style.line_height = self.line_spin.value()
        style.alignment = self.alignment_combo.currentText()
        style.ui_scale = round(self.scale_spin.value(), 2)
        style.style_dialogue = self.style_dialogue_check.isChecked()
        style.separate_dialogue = self.separate_dialogue_check.isChecked()
        style.auto_scroll = self.auto_scroll_check.isChecked()
        return style

    def _refresh_preview(self) -> None:
        style = self.collect()
        self.preview.setHtml(style.render(_SAMPLE))

    def _save(self) -> None:
        style = self.collect()
        style.save()
        self._on_save(style)


def QApplication_font_family() -> str:
    from PySide6.QtWidgets import QApplication
    return QApplication.instance().font().family()

"""Player-facing reading style: fonts, colors, spacing, alignment, scaling.

Everything lives in one StoryStyle dataclass persisted as JSON in
QSettings. It does three jobs: restyle the app (UI scaling + background
and accent colors on top of the dark/light theme), restyle the story
transcript (per-element fonts for player lines, dialogue, narration and
system notes, rendered as HTML), and hold reading behavior switches
(auto-scroll, dialogue separation and styling).
"""
from __future__ import annotations

import html as _html
import json
from dataclasses import asdict, dataclass, fields
from typing import Any

from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication

SETTINGS_KEY = "style/json"

ELEMENTS = ("player", "dialogue", "narration", "system")

_DEFAULTS: dict[str, dict[str, Any]] = {
    "player": {"family": "", "size": 11, "bold": False, "italic": False,
               "color": "#7fb4ff"},
    "dialogue": {"family": "", "size": 11, "bold": False, "italic": True,
                 "color": "#e8c47a"},
    "narration": {"family": "", "size": 11, "bold": False, "italic": False,
                  "color": ""},
    "system": {"family": "monospace", "size": 10, "bold": False,
               "italic": False, "color": "#9aa4b2"},
}


@dataclass
class StoryStyle:
    # per element (player / dialogue / narration / system)
    player_family: str = ""
    player_size: int = 11
    player_bold: bool = False
    player_italic: bool = False
    player_color: str = "#7fb4ff"
    dialogue_family: str = ""
    dialogue_size: int = 11
    dialogue_bold: bool = False
    dialogue_italic: bool = True
    dialogue_color: str = "#e8c47a"
    narration_family: str = ""
    narration_size: int = 11
    narration_bold: bool = False
    narration_italic: bool = False
    narration_color: str = ""
    system_family: str = "monospace"
    system_size: int = 10
    system_bold: bool = False
    system_italic: bool = False
    system_color: str = "#9aa4b2"
    # canvas
    background: str = ""            # "" follows the theme
    accent: str = ""                # "" follows the theme
    paragraph_spacing: int = 8      # px between messages
    line_height: int = 130          # percent
    alignment: str = "left"         # left | center | justify
    ui_scale: float = 1.0
    style_dialogue: bool = True     # quoted speech gets the dialogue style
    separate_dialogue: bool = True  # each line of speech on its own block
    auto_scroll: bool = True        # follow new text when already at bottom

    # ---- persistence -----------------------------------------------------------

    @classmethod
    def load(cls) -> "StoryStyle":
        from PySide6.QtCore import QSettings
        raw = QSettings().value(SETTINGS_KEY)
        if not raw:
            return cls()
        try:
            data = json.loads(str(raw))
        except ValueError:
            return cls()
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in data.items() if k in known})

    def save(self) -> None:
        from PySide6.QtCore import QSettings
        QSettings().setValue(SETTINGS_KEY, json.dumps(asdict(self)))

    # ---- app-level ---------------------------------------------------------------

    def apply_to_app(self, app: QApplication,
                     base_font: QFont | None = None) -> None:
        """UI scaling + custom canvas colors layered over the theme."""
        base = base_font or app.font()
        scaled = QFont(base)
        size = max(6, round(base.pointSize() * self.ui_scale))
        scaled.setPointSize(size)
        app.setFont(scaled)
        if self.background or self.accent:
            palette = app.palette()
            if self.background:
                color = QColor(self.background)
                palette.setColor(QPalette.ColorRole.Window, color)
                palette.setColor(QPalette.ColorRole.Base,
                                 color.darker(112))
            if self.accent:
                accent = QColor(self.accent)
                palette.setColor(QPalette.ColorRole.Highlight, accent)
                palette.setColor(QPalette.ColorRole.HighlightedText,
                                 QColor("#ffffff")
                                 if accent.lightness() < 128
                                 else QColor("#101010"))
            app.setPalette(palette)

    # ---- transcript rendering -------------------------------------------------------

    def _element_style(self, element: str) -> str:
        spec = {
            "family": getattr(self, f"{element}_family"),
            "size": getattr(self, f"{element}_size"),
            "bold": getattr(self, f"{element}_bold"),
            "italic": getattr(self, f"{element}_italic"),
            "color": getattr(self, f"{element}_color"),
        }
        bits = []
        if spec["family"]:
            bits.append(f"font-family:'{spec['family']}';")
        bits.append(f"font-size:{spec['size']}pt;")
        if spec["bold"]:
            bits.append("font-weight:bold;")
        if spec["italic"]:
            bits.append("font-style:italic;")
        if spec["color"]:
            bits.append(f"color:{spec['color']};")
        return " ".join(bits)

    def _wrap(self, text: str, element: str, extra: str = "") -> str:
        align = {"left": "left", "center": "center",
                 "justify": "justify"}[self.alignment]
        return (f"<div style='margin-bottom:{self.paragraph_spacing}px;"
                f"line-height:{self.line_height}%;text-align:{align};"
                f"{extra}'>"
                f"<span style='{self._element_style(element)}'>{text}</span>"
                f"</div>")

    def render(self, messages: list[dict]) -> str:
        """HTML transcript: player lines, narration, quoted dialogue and
        system notes each in their own style."""
        import re
        chunks: list[str] = []
        for message in messages:
            role = message.get("role")
            content = str(message.get("content", ""))
            if role == "user":
                chunks.append(self._wrap("» " + _html.escape(content),
                                         "player"))
            elif role == "system":
                chunks.append(self._wrap(_html.escape(content), "system"))
            elif role == "assistant":
                chunks.extend(self._render_prose(content))
        body = "".join(chunks)
        bg = f"background-color:{self.background};" if self.background else ""
        return (f"<html><body style='{bg}'>"
                f"<div style='line-height:{self.line_height}%'>{body}</div>"
                f"</body></html>")

    def _render_prose(self, content: str) -> list[str]:
        """Split assistant prose into narration and quoted dialogue."""
        import re
        if not self.style_dialogue:
            return [self._wrap(_html.escape(content).replace("\n", "<br>"),
                               "narration")]
        pattern = re.compile(r"(“[^“”]+”|\"[^\"]+\")")
        out: list[str] = []
        pos = 0
        for match in pattern.finditer(content):
            before = content[pos:match.start()]
            if before.strip():
                out.append(self._wrap(
                    _html.escape(before).replace("\n", "<br>"),
                    "narration"))
            quote = _html.escape(match.group(0))
            if self.separate_dialogue:
                out.append(self._wrap(quote, "dialogue",
                                      "margin-left:24px;"))
            else:
                out.append(f"<span style='{self._element_style('dialogue')}'>"
                           f"{quote}</span>")
            pos = match.end()
        tail = content[pos:]
        if tail.strip():
            out.append(self._wrap(_html.escape(tail).replace("\n", "<br>"),
                                  "narration"))
        return out or [self._wrap("", "narration")]

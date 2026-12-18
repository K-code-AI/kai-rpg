"""Scrollable content helper: keeps tall dialogs/pages usable on short screens.

Qt clips what does not fit; wrapping content in a QScrollArea (resizable to
the widget, no frame) makes it scrollable instead. Buttons and other chrome
stay outside the area so they remain reachable.
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QScrollArea, QWidget


def scrollable(content: QWidget) -> QScrollArea:
    """Wrap `content` so it scrolls instead of being clipped."""
    area = QScrollArea()
    area.setWidget(content)
    area.setWidgetResizable(True)
    area.setFrameShape(QScrollArea.Shape.NoFrame)
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
    return area
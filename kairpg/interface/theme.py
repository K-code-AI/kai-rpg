"""App theme: a persisted dark/light switch (View menu).

Dark mode is the classic Fusion dark palette — style-agnostic, applied at
runtime, remembered in QSettings ("ui/dark_theme"). With no saved choice we
follow the system palette: if the desktop is already dark, so are we.
"""
from __future__ import annotations

from PySide6.QtCore import QSettings
from PySide6.QtGui import QBrush, QColor, QPalette
from PySide6.QtWidgets import QApplication

SETTINGS_KEY = "ui/dark_theme"


def system_prefers_dark() -> bool:
    window = QApplication.instance().palette().color(QPalette.ColorRole.Window)
    luminance = (0.299 * window.red() + 0.587 * window.green()
                 + 0.114 * window.blue()) / 255.0
    return luminance < 0.5


def saved_choice() -> bool:
    raw = QSettings().value(SETTINGS_KEY)
    if raw is None:
        return system_prefers_dark()
    return str(raw).lower() in ("true", "1", "yes")


def apply_theme(app: QApplication, dark: bool, *, persist: bool = True) -> None:
    app.setStyle("Fusion")
    if dark:
        palette = QPalette()
        win = QColor(32, 33, 36)
        base = QColor(24, 25, 28)
        text = QColor(224, 226, 230)
        disabled = QColor(128, 132, 140)
        accent = QColor(60, 100, 160)
        palette.setColor(QPalette.ColorRole.Window, win)
        palette.setColor(QPalette.ColorRole.WindowText, text)
        palette.setColor(QPalette.ColorRole.Base, base)
        palette.setColor(QPalette.ColorRole.AlternateBase, QColor(38, 39, 43))
        palette.setColor(QPalette.ColorRole.Text, text)
        palette.setColor(QPalette.ColorRole.Button, QColor(43, 44, 48))
        palette.setColor(QPalette.ColorRole.ButtonText, text)
        palette.setColor(QPalette.ColorRole.ToolTipBase, base)
        palette.setColor(QPalette.ColorRole.ToolTipText, text)
        palette.setColor(QPalette.ColorRole.Highlight, accent)
        palette.setColor(QPalette.ColorRole.HighlightedText, QColor(255, 255, 255))
        palette.setColor(QPalette.ColorRole.Link, QColor(110, 160, 220))
        palette.setColor(QPalette.ColorRole.PlaceholderText, disabled)
        for role in (QPalette.ColorRole.WindowText, QPalette.ColorRole.Text,
                     QPalette.ColorRole.ButtonText):
            palette.setBrush(QPalette.ColorGroup.Disabled, role, QBrush(disabled))
        app.setPalette(palette)
    else:
        app.setPalette(app.style().standardPalette())
    if persist:
        QSettings().setValue(SETTINGS_KEY, "true" if dark else "false")


def apply_saved_theme(app: QApplication) -> None:
    """Apply the persisted (or system-derived) theme at startup."""
    apply_theme(app, saved_choice(), persist=False)

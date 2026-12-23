"""
Applies the selected theme (light or dark palette) and the application stylesheet.
"""

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

from .config_service import SettingsObserver, config_service

_ASSETS_PATH = Path(__file__).resolve().parent.parent / "assets"


class ThemeService(SettingsObserver):
    """Keeps the application palette in line with the "theme" setting. Qt repaints the windows itself."""

    def __init__(self, qt_app: QApplication):
        self.qt_app = qt_app
        self._apply_palette(config_service.get_settings().theme)
        stylesheet = (_ASSETS_PATH / "style.qss").read_text(encoding="utf-8")
        qt_app.setStyleSheet(stylesheet.replace("{assets_path}", _ASSETS_PATH.as_posix()))
        config_service.add_observer(self)

    def on_settings_changed(self, key: str, old_value, new_value):
        if key == "theme":
            self._apply_palette(new_value)

    def _apply_palette(self, theme: str):
        self.qt_app.setPalette(self._dark_palette() if theme == "dark" else self.qt_app.style().standardPalette())

    @staticmethod
    def _dark_palette() -> QPalette:
        palette = QPalette()
        palette.setColor(QPalette.ColorRole.Window, QColor(53, 53, 53))
        palette.setColor(QPalette.ColorRole.WindowText, Qt.GlobalColor.white)
        palette.setColor(QPalette.ColorRole.Base, QColor(25, 25, 25))
        palette.setColor(QPalette.ColorRole.AlternateBase, QColor(53, 53, 53))
        palette.setColor(QPalette.ColorRole.ToolTipBase, Qt.GlobalColor.white)
        palette.setColor(QPalette.ColorRole.ToolTipText, Qt.GlobalColor.white)
        palette.setColor(QPalette.ColorRole.Text, Qt.GlobalColor.white)
        palette.setColor(QPalette.ColorRole.Button, QColor(53, 53, 53))
        palette.setColor(QPalette.ColorRole.ButtonText, Qt.GlobalColor.white)
        palette.setColor(QPalette.ColorRole.BrightText, Qt.GlobalColor.red)
        palette.setColor(QPalette.ColorRole.Link, QColor(42, 130, 218))
        palette.setColor(QPalette.ColorRole.Highlight, QColor(42, 130, 218))
        palette.setColor(QPalette.ColorRole.HighlightedText, Qt.GlobalColor.black)
        return palette

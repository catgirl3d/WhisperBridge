"""
System tray icon with its context menu.
"""

from pathlib import Path
from typing import Callable

from loguru import logger
from PySide6.QtCore import QObject
from PySide6.QtGui import QAction, QFont, QIcon
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from ..core.config import BUILD_OCR_ENABLED
from ..services.config_service import config_service

_ICON_PATH = Path(__file__).parent.parent / "assets" / "icons" / "app_icon.png"

# Black text on a light background whatever the application theme is
_MENU_STYLE = (
    "QMenu { background-color: rgba(255,255,255,240); color: #111111; }"
    "QMenu::item { color: #111111; }"
    "QMenu::item:disabled { color: #cfcfcf; }"
    "QMenu::separator { height: 1px; background: rgba(0,0,0,0.08); margin: 6px 0; }"
)


class TrayManager(QObject):
    """Creates the tray icon and calls the given callbacks from its menu."""

    def __init__(
        self,
        on_toggle_overlay: Callable[[], None],
        on_open_settings: Callable[[], None],
        on_exit_app: Callable[[], None],
        on_activate_ocr: Callable[[], None],
    ):
        super().__init__()
        self._on_toggle_overlay = on_toggle_overlay

        self.tray_menu = QMenu()
        self.tray_menu.setStyleSheet(_MENU_STYLE)

        show_action = self._add_action("Translator Window", on_toggle_overlay)
        bold_font = QFont()
        bold_font.setBold(True)
        show_action.setFont(bold_font)
        self.tray_menu.setDefaultAction(show_action)

        self.activate_ocr_action = self._add_action("Activate OCR", on_activate_ocr)
        self.activate_ocr_action.setVisible(BUILD_OCR_ENABLED)
        self.update_ocr_action_state()

        self._add_action("Settings", on_open_settings)
        self.tray_menu.addSeparator()
        self._add_action("Exit", on_exit_app)

        self.tray_icon = QSystemTrayIcon(QIcon(str(_ICON_PATH)), self)
        self.tray_icon.setContextMenu(self.tray_menu)
        self.tray_icon.activated.connect(self._on_tray_activated)
        self.tray_icon.show()
        logger.info("System tray icon created")

    def _add_action(self, text: str, callback: Callable[[], None]) -> QAction:
        action = QAction(text, self)
        action.triggered.connect(callback)
        self.tray_menu.addAction(action)
        return action

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason):
        # A double click sends Trigger and then DoubleClick: reacting to both would hide the window again
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self._on_toggle_overlay()

    def update_ocr_action_state(self):
        """Enable the OCR menu action according to the build and the settings."""
        self.activate_ocr_action.setEnabled(BUILD_OCR_ENABLED and config_service.get_settings().ocr_enabled)

    def dispose(self):
        """Remove the icon from the tray."""
        self.tray_icon.hide()

    def is_available(self) -> bool:
        """Check if the system tray is available."""
        return QSystemTrayIcon.isSystemTrayAvailable()

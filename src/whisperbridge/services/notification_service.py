"""
System tray notifications that can be shown from any thread.
"""

from typing import Optional

from loguru import logger
from PySide6.QtCore import QObject, Signal, Slot
from PySide6.QtWidgets import QSystemTrayIcon

_DURATION_MS = 3000


class NotificationService(QObject):
    """Shows notifications through the tray icon unless they are turned off in the settings."""

    # The signal brings calls from other threads to the main one
    _show_requested = Signal(str, str, object)

    def __init__(self):
        super().__init__()
        self.tray_manager = None
        self._enabled = True
        self._show_requested.connect(self._show)

    def set_tray_manager(self, tray_manager):
        self.tray_manager = tray_manager

    def set_enabled(self, enabled: bool):
        self._enabled = enabled

    def info(self, message: str, title: str = "WhisperBridge"):
        self._show_requested.emit(message, title, QSystemTrayIcon.MessageIcon.Information)

    def warning(self, message: str, title: str = "WhisperBridge"):
        self._show_requested.emit(message, title, QSystemTrayIcon.MessageIcon.Warning)

    def error(self, message: str, title: str = "WhisperBridge"):
        self._show_requested.emit(message, title, QSystemTrayIcon.MessageIcon.Critical)

    @Slot(str, str, object)
    def _show(self, message: str, title: str, icon: QSystemTrayIcon.MessageIcon):
        if self._enabled and self.tray_manager and self.tray_manager.is_available():
            self.tray_manager.tray_icon.showMessage(title, message, icon, _DURATION_MS)
            logger.debug(f"Notification shown: {message}")
        else:
            logger.debug(f"Notification not shown (disabled or no tray): {message}")


_notification_service: Optional[NotificationService] = None


def get_notification_service() -> NotificationService:
    """Get the global notification service instance."""
    global _notification_service
    if _notification_service is None:
        _notification_service = NotificationService()
    return _notification_service

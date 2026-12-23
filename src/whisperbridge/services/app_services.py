"""
Creates the application services and connects them to each other.
"""

from typing import Callable, Optional

from loguru import logger
from PySide6.QtCore import QObject, Slot

from ..core.api_manager import init_api_manager
from .config_service import config_service
from .copy_translate_service import CopyTranslateService
from .hotkey_service import HotkeyService
from .notification_service import get_notification_service
from .ui_service import UIService


class AppServices(QObject):
    """Owns the services for the lifetime of the application."""

    def __init__(self, app):
        super().__init__()
        self.app = app
        self.ui_service: Optional[UIService] = None
        self.notification_service = get_notification_service()
        self.copy_translate_service: Optional[CopyTranslateService] = None
        self.hotkey_service: Optional[HotkeyService] = None

    def setup_services(self, on_translate: Callable, on_quick_translate: Callable, on_copy_translate: Callable):
        """Create the services. The callbacks run in the hotkey thread."""
        self._hotkey_callbacks = {
            "on_translate": on_translate,
            "on_quick_translate": on_quick_translate,
            "on_copy_translate": on_copy_translate,
        }

        self.ui_service = UIService(app=self.app)
        self.notification_service.set_tray_manager(self.ui_service.tray_manager)
        self.notification_service.set_enabled(config_service.get_settings().show_notifications)

        self.hotkey_service = HotkeyService()
        self.copy_translate_service = CopyTranslateService(hotkey_service=self.hotkey_service)
        self.copy_translate_service.result_ready.connect(self.on_copy_translate_result)
        self.reload_hotkeys()

        # The app is usable without API clients: a key can be entered in the settings
        try:
            init_api_manager()
        except Exception:
            logger.exception("Failed to initialize the API manager")

    def reload_hotkeys(self):
        """Register the hotkeys from the settings and (re)start listening."""
        self.hotkey_service.clear_hotkeys()
        self.hotkey_service.register_application_hotkeys(config_service=config_service, **self._hotkey_callbacks)
        if self.hotkey_service.is_running():
            started = self.hotkey_service.reload_hotkeys()
        else:
            started = self.hotkey_service.start()
        if not started:
            logger.warning("Hotkeys are not active")

    def stop_hotkeys(self):
        if self.hotkey_service:
            self.hotkey_service.stop()

    @Slot(str, str, bool)
    def on_copy_translate_result(self, clipboard_text: str, translated_text: str, auto_copy: bool):
        """Brings the result from the hotkey thread to the main one."""
        self.ui_service.handle_copy_translate(clipboard_text, translated_text, auto_copy)

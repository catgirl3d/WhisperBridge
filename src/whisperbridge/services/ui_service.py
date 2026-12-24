"""
UI service: owns the application's windows and tray icon and runs user actions on them.
"""

import functools
from typing import Dict, Optional

import pyperclip
from loguru import logger
from PySide6.QtCore import QThread
from PySide6.QtGui import QGuiApplication, QPixmap
from PySide6.QtWidgets import QApplication

from ..core.api_manager.errors import APIError
from ..core.config import BUILD_OCR_ENABLED
from ..ui_qt.overlay_window import OverlayWindow
from ..ui_qt.reader_window import ReaderWindow
from ..ui_qt.selection_overlay import SelectionOverlayQt
from ..ui_qt.settings_dialog import SettingsDialog
from ..ui_qt.tray import TrayManager
from ..ui_qt.workers import CaptureOcrTranslateWorker
from .config_service import config_service
from .notification_service import get_notification_service
from .screen_capture_service import take_screenshot, to_pil_image


def ui_action(func):
    """Run a UIService method on the main thread only; log a failure and tell the user about it."""

    @functools.wraps(func)
    def wrapper(self, *args, **kwargs):
        app = QApplication.instance()
        if app and QThread.currentThread() != app.thread():
            logger.error(f"UIService.{func.__name__} was called from a background thread, call blocked")
            return
        try:
            func(self, *args, **kwargs)
        except Exception as e:
            logger.exception(f"UIService.{func.__name__} failed")
            get_notification_service().error(f"Something went wrong: {e}")

    return wrapper


class UIService:
    """Creates, shows and closes windows. Not a QObject: worker signals must arrive through QtApp."""

    def __init__(self, app):
        self.app = app
        self.overlay_windows: Dict[str, OverlayWindow] = {}
        self.settings_dialog: Optional[SettingsDialog] = None
        self.reader_window: Optional[ReaderWindow] = None
        self._create_ui_components()

    def _create_ui_components(self):
        self.tray_manager = TrayManager(
            on_toggle_overlay=self.toggle_overlay,
            on_open_settings=self.open_settings,
            on_exit_app=self.app.exit_app,
            on_activate_ocr=self.activate_ocr,
        )
        self.selection_overlay = SelectionOverlayQt()
        self.selection_overlay.selectionCompleted.connect(self._on_selection_completed)
        self.selection_overlay.selectionCanceled.connect(self._on_selection_canceled)

    # --- Windows ----------------------------------------------------------------

    @ui_action
    def open_settings(self, tab_title: Optional[str] = None):
        """Show the settings dialog with the current values, optionally on the given tab."""
        logger.info(f"Opening settings, tab={tab_title!r}")
        if self.settings_dialog is None:
            self.settings_dialog = SettingsDialog(app=self.app)
        elif not self.settings_dialog.isVisible():
            self.settings_dialog.load_settings()
        if tab_title:
            self.settings_dialog.select_tab_by_title(tab_title)

        self.settings_dialog.show()
        self.settings_dialog.raise_()
        self.settings_dialog.activateWindow()

    def _get_overlay(self, overlay_id: str) -> OverlayWindow:
        if overlay_id not in self.overlay_windows:
            self.overlay_windows[overlay_id] = OverlayWindow(ui_service=self)
        return self.overlay_windows[overlay_id]

    @ui_action
    def show_overlay_window(self, original_text: str, translated_text: str, overlay_id: str, error: Optional[APIError] = None):
        """Show a translation result in the overlay with the given id."""
        logger.info(f"Showing overlay '{overlay_id}', error={error!r}")
        self._get_overlay(overlay_id).show_overlay(original_text, translated_text, error=error)

    @ui_action
    def toggle_overlay(self):
        """Show or hide the translator window."""
        overlay = self._get_overlay("main")
        if overlay.isVisible():
            overlay.dismiss()
        else:
            overlay.show_overlay()

    @ui_action
    def show_reader_window(self, text: str):
        """Show text in the reader window."""
        if self.reader_window is None:
            self.reader_window = ReaderWindow()
        self.reader_window.show_text(text)

    # --- OCR --------------------------------------------------------------------

    @ui_action
    def activate_ocr(self):
        """Let the user select an area on a still picture of the desktop: menus and tooltips would vanish from the live one."""
        if self.selection_overlay.isVisible():
            return  # the hotkey was pressed again: the new picture would show the dark selection window
        if not BUILD_OCR_ENABLED:
            get_notification_service().error("OCR is not available in this build.")
            return
        if not config_service.get_settings().ocr_enabled:
            get_notification_service().error("OCR is disabled in settings.")
            return

        desktop = QGuiApplication.primaryScreen().virtualGeometry()
        picture = take_screenshot(desktop)
        if picture is None:
            get_notification_service().error("Screen capture failed")
            return
        self.selection_overlay.start(picture, desktop)

    def _on_selection_canceled(self):
        get_notification_service().info("Canceled")

    @ui_action
    def _on_selection_completed(self, selected: QPixmap):
        """Recognize and translate the selected part of the picture."""
        # QtApp's slot brings the result back to the main thread
        worker = CaptureOcrTranslateWorker(image=to_pil_image(selected))
        self.app.create_and_run_worker(worker, self.app._handle_worker_finished)

    # --- Results of background work -----------------------------------------------

    @ui_action
    def handle_worker_finished(self, original_text: str, translated_text: str, error: Optional[APIError] = None):
        """Show the OCR result. No text and no error means that the recognition was canceled."""
        if original_text or error:
            self.show_overlay_window(original_text, translated_text, "ocr", error)

    @ui_action
    def handle_copy_translate(self, original_text: str, translated_text: str, error: Optional[APIError] = None):
        """Show the copy-translate result, then copy the translation if the settings ask for it."""
        self.show_overlay_window(original_text, translated_text, "copy_translate", error)

        # Neither half a translation nor "", which would wipe the clipboard
        if translated_text and not error and config_service.get_settings().auto_copy_translated:
            pyperclip.copy(translated_text)
            logger.info("Translated text copied to clipboard (auto_copy_translated enabled)")

    # --- Shutdown -----------------------------------------------------------------

    @ui_action
    def shutdown_ui(self):
        """Remove the tray icon and hide the windows."""
        self.tray_manager.dispose()
        for overlay in self.overlay_windows.values():
            overlay.dismiss()
        if self.reader_window:
            self.reader_window.dismiss()
        self.overlay_windows.clear()

"""
UI service: owns the application's windows and tray icon and runs user actions on them.
"""

import functools
from typing import Dict, Optional

import pyperclip
from loguru import logger
from PySide6.QtCore import QThread
from PySide6.QtWidgets import QApplication

from ..core.api_manager.errors import APIError
from ..core.config import BUILD_OCR_ENABLED
from ..ui_qt.overlay_window import OverlayWindow
from ..ui_qt.reader_window import ReaderWindow
from ..ui_qt.selection_overlay import SelectionOverlayQt
from ..ui_qt.settings_dialog import SettingsDialog
from ..ui_qt.tray import TrayManager
from ..ui_qt.workers import CaptureOcrTranslateWorker
from ..utils.screen_utils import Rectangle
from .config_service import config_service
from .notification_service import get_notification_service
from .screen_capture_service import get_capture_service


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

    MAX_FROZEN_CAPTURE_MEGAPIXELS = 32.0

    def __init__(self, app):
        self.app = app
        self.overlay_windows: Dict[str, OverlayWindow] = {}
        self.settings_dialog: Optional[SettingsDialog] = None
        self.reader_window: Optional[ReaderWindow] = None
        self._frozen_capture = None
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
        """Let the user select a screen area to recognize."""
        if not BUILD_OCR_ENABLED:
            get_notification_service().error("OCR is not available in this build.")
            return
        if not config_service.get_settings().ocr_enabled:
            get_notification_service().error("OCR is disabled in settings.")
            return

        # Select on a still frame of the desktop; without one the selection works on the live screen
        capture = get_capture_service().capture_virtual_desktop()
        if capture.success and self._is_within_frame_limit(capture.image):
            self._frozen_capture = capture
            self.selection_overlay.start(frozen_image=capture.image, frozen_rect=capture.rectangle)
        else:
            self._frozen_capture = None
            self.selection_overlay.start()

    def _is_within_frame_limit(self, image) -> bool:
        """Check whether the still frame is small enough to keep in memory."""
        width, height = image.size
        megapixels = width * height / 1_000_000
        if megapixels <= self.MAX_FROZEN_CAPTURE_MEGAPIXELS:
            return True
        logger.warning(f"Desktop frame is too large to freeze ({megapixels:.1f} MP), selecting on the live screen")
        return False

    def _on_selection_canceled(self):
        self._frozen_capture = None
        get_notification_service().info("Canceled")

    @ui_action
    def _on_selection_completed(self, rect):
        """Recognize and translate the selected area.

        ``rect`` is in Qt logical virtual-desktop coordinates, the space of ``QScreen.geometry()``.
        """
        frozen, self._frozen_capture = self._frozen_capture, None
        region = Rectangle(rect.x(), rect.y(), rect.width(), rect.height())
        capture_service = get_capture_service()

        capture = None
        if frozen is not None:
            capture = capture_service.crop_captured_image(
                captured_image=frozen.image,
                captured_rectangle=frozen.rectangle,
                target_rectangle=region,
            )
            if not capture.success:
                logger.warning(f"Failed to crop the frozen frame, capturing the screen: {capture.error_message}")
        if capture is None or not capture.success:
            capture = capture_service.capture_area(region)
        if not capture.success:
            get_notification_service().error("Screen capture failed")
            return

        # QtApp's slot brings the result back to the main thread
        self.app.create_and_run_worker(CaptureOcrTranslateWorker(image=capture.image), self.app._handle_worker_finished)

    # --- Results of background work -----------------------------------------------

    @ui_action
    def handle_worker_finished(self, original_text: str, translated_text: str, overlay_id: str, error: Optional[APIError] = None):
        """Show the OCR result. An empty overlay_id means there is none: canceled or crashed."""
        if overlay_id:
            self.show_overlay_window(original_text, translated_text, overlay_id, error)
        elif error:
            get_notification_service().error(f"Processing error: {error.message}")

    @ui_action
    def handle_copy_translate(self, original_text: str, translated_text: str, error: Optional[APIError] = None):
        """Show the copy-translate result, then copy the translation if the settings ask for it."""
        self.show_overlay_window(original_text, translated_text, "copy_translate", error)

        # pyperclip.copy("") would wipe the clipboard
        if translated_text and config_service.get_settings().auto_copy_translated:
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

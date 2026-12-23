"""
Qt application class: creates the services and connects settings, hotkeys and workers to them.
"""

import sys
import time
from pathlib import Path
from typing import Optional, Protocol, cast

from loguru import logger
from PySide6.QtCore import QObject, QThread, Signal, Slot
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from ..core.api_manager import get_api_manager
from ..core.updater import RESTART_EXIT_CODE
from ..core.version import __version__
from ..services.app_services import AppServices
from ..services.config_service import SettingsObserver, config_service
from ..services.theme_service import ThemeService
from .workers import UpdateCheckWorker, start_qt_worker

_ICON_PATH = Path(__file__).parent.parent / "assets" / "icons" / "app_icon.png"


class RunnableWorker(Protocol):
    """Protocol for QObject workers that can be run by the factory."""
    finished: Signal

    def run(self): ...
    def moveToThread(self, thread: QThread): ...
    def deleteLater(self): ...


class QtApp(QObject, SettingsObserver):
    """The running application."""

    # Hotkeys fire in a background thread, these signals bring them to the main one
    toggle_overlay_signal = Signal()
    activate_ocr_signal = Signal()

    def __init__(self):
        super().__init__()
        self.qt_app = cast(QApplication, QApplication.instance() or QApplication(sys.argv))
        self.qt_app.setApplicationName("WhisperBridge")
        self.qt_app.setApplicationVersion(__version__)
        self.qt_app.setOrganizationName("WhisperBridge")
        self.qt_app.setWindowIcon(QIcon(str(_ICON_PATH)))
        # The tray keeps the app running when all windows are closed
        self.qt_app.setQuitOnLastWindowClosed(False)
        self.qt_app.aboutToQuit.connect(self.shutdown)

        self._worker_threads: list = []  # (thread, worker) pairs, kept from garbage collection
        self.services: Optional[AppServices] = None
        self.is_running = False
        self.shutdown_requested = False

        config_service.add_observer(self)
        self.toggle_overlay_signal.connect(self._toggle_overlay_slot)
        self.activate_ocr_signal.connect(self._activate_ocr_slot)

    def initialize(self):
        """Create the theme and all services."""
        started = time.time()
        self.theme_service = ThemeService(self.qt_app)
        self.services = AppServices(app=self)
        self.services.setup_services(
            on_translate=self.activate_ocr_signal.emit,
            on_quick_translate=self.toggle_overlay_signal.emit,
            on_copy_translate=self._on_copy_translate_hotkey,
        )

        # Only the packaged exe can update itself
        if getattr(sys, "frozen", False):
            self.create_and_run_worker(UpdateCheckWorker(), self._on_startup_update_check)

        self.is_running = True
        logger.info(f"WhisperBridge initialized in {time.time() - started:.2f}s")

    def on_settings_changed(self, key: str, old_value, new_value):
        """Apply a changed setting to the running services."""
        if key in ("translate_hotkey", "quick_translate_hotkey", "copy_translate_hotkey"):
            self.services.reload_hotkeys()
        elif key == "ocr_enabled":
            self.services.ui_service.tray_manager.update_ocr_action_state()
        elif key == "show_notifications":
            self.services.notification_service.set_enabled(new_value)

    def _on_copy_translate_hotkey(self):
        """Runs in the hotkey thread: the service waits for the clipboard and the network."""
        self.services.copy_translate_service.run()

    # UIService is not a QObject: these slots are what brings the calls to the main thread

    @Slot()
    def _toggle_overlay_slot(self):
        self.services.ui_service.toggle_overlay()

    @Slot()
    def _activate_ocr_slot(self):
        self.services.ui_service.activate_ocr()

    @Slot(str, str, str, str)
    def _handle_worker_finished(self, original_text: str, translated_text: str, overlay_id: str, error_message: str = ""):
        self.services.ui_service.handle_worker_finished(original_text, translated_text, overlay_id, error_message)

    def create_and_run_worker(self, worker: RunnableWorker, on_finished):
        """Centralized creates, configures, and starts a QThread for the worker."""
        started_worker, thread = start_qt_worker(worker, on_finished)
        self._worker_threads.append((thread, started_worker))
        thread.finished.connect(
            lambda: self._worker_threads.remove((thread, started_worker))
            if (thread, started_worker) in self._worker_threads
            else None
        )
        logger.info(f"Started worker {started_worker.__class__.__name__} in a new thread.")
        return thread, started_worker

    @Slot(object, str)
    def _on_startup_update_check(self, update, error_message: str):
        """Tell the user about a new version; a failed check stays silent (the worker logs it)."""
        if update:
            self.services.notification_service.info(f"Version {update.version} is available. Update it in Settings > General.")

    def restart_for_update(self):
        """Quit so that main() can swap in the downloaded exe and start it."""
        logger.info("Restarting to install the update")
        self.qt_app.exit(RESTART_EXIT_CODE)

    def exit_app(self):
        """Exit the application."""
        logger.info("Exit application requested from tray")
        self.qt_app.quit()

    def run(self):
        """Run the application main loop."""
        if not self.is_running:
            self.initialize()

        try:
            return self.qt_app.exec()
        finally:
            self.shutdown()

    def shutdown(self):
        """Shutdown the application gracefully."""
        if self.shutdown_requested:
            return
        self.shutdown_requested = True

        logger.info("Shutting down WhisperBridge...")

        self.is_running = False

        # Cancel and drain workers before tearing down services that receive their signals.
        worker_threads = list(self._worker_threads)
        shutdown_deadline = time.monotonic() + 5.0

        # Pass 1: signal cancellation and quit for every worker concurrently,
        # so no thread's wait blocks another worker from receiving its cancel.
        for thread, worker in worker_threads:
            try:
                request_cancel = getattr(worker, "request_cancel", None)
                if callable(request_cancel):
                    request_cancel()
            except Exception as e:
                logger.warning(f"Error requesting worker cancellation: {e}")

            try:
                thread.quit()
            except Exception as e:
                logger.warning(f"Error stopping worker thread: {e}")

        # Pass 2: bounded join within the shared deadline.
        threads = [thread for thread, _ in worker_threads]
        while any(thread.isRunning() for thread in threads):
            remaining_ms = int((shutdown_deadline - time.monotonic()) * 1000)
            if remaining_ms <= 0:
                break
            for thread in threads:
                if thread.isRunning():
                    thread.wait(min(100, remaining_ms))

        for thread, worker in worker_threads:
            if thread.isRunning():
                logger.warning(
                    f"Worker thread {worker.__class__.__name__} did not stop during shutdown"
                )

        # One failed step must not skip the others
        steps = [get_api_manager().shutdown]  # provider clients hold HTTP connection pools
        if self.services:
            steps = [self.services.stop_hotkeys, self.services.ui_service.shutdown_ui, *steps]
        for step in steps:
            try:
                step()
            except Exception:
                logger.exception(f"Shutdown step {step.__qualname__} failed")

        logger.info("WhisperBridge shutdown complete")


# Global application instance
_qt_app_instance: Optional[QtApp] = None


def get_qt_app() -> QtApp:
    """Get the global Qt application instance."""
    global _qt_app_instance
    if _qt_app_instance is None:
        _qt_app_instance = QtApp()
    return _qt_app_instance


def init_qt_app() -> QtApp:
    """Initialize and return the Qt application instance."""
    app = get_qt_app()
    if not app.is_running:
        app.initialize()
    return app

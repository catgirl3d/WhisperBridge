"""
Overlay window implementation for Qt-based UI.
"""

import time

import pyperclip
from loguru import logger
from PySide6.QtCore import (
    QEvent,
    QSize,
    Qt,
    QTimer,
)
from PySide6.QtGui import QAction, QIcon, QTextCursor, QTransform
from PySide6.QtWidgets import QMenu, QMessageBox, QPushButton, QTextEdit

from ..core.config import is_llm_provider, validate_api_key_format
from ..core.provider_catalog import APIProvider
from ..services.config_service import SettingsObserver, config_service
from ..utils.language_utils import detect_language, get_language_name, get_supported_languages
from .styled_overlay_base import StyledOverlayWindow
from .translator_settings_dialog import TranslatorSettingsDialog
from .translator_view import TranslatorView
from .workers import StyleWorker, TranslationWorker, start_qt_worker

API_STATE_SETTINGS = ("api_provider", "openai_api_key", "google_api_key", "deepl_api_key")


class OverlayWindow(StyledOverlayWindow, SettingsObserver):
    """Overlay window for displaying translation results."""

    def __init__(self, ui_service):
        """Initialize the overlay window.

        The overlay owns orchestration, settings policy, signals, and business logic;
        TranslatorView owns the translator widget tree and its presentation state.

        Args:
            ui_service: UIService that opens the settings and reader windows.
        """
        super().__init__(title="Translator")
        self._ui_service = ui_service
        self._translator_settings_dialog = None
        self._translation_start_time = None
        self._translation_worker = None
        self._translation_thread = None
        self._style_worker = None
        self._style_thread = None

        # Loading animation: rotating icon in the compact view, dots after the text in the full one
        self._loading_timer = QTimer(self)
        self._loading_timer.timeout.connect(self._update_loading_animation)
        self._loading_rotation = 0
        self._loading_text = ""

        settings = config_service.get_settings()
        self.view = TranslatorView(
            get_supported_languages(),
            settings.text_styles,
            settings.ui_source_language,
            settings.ui_target_language,
            settings.compact_view,
            settings.overlay_side_buttons_autohide,
            settings.translator_font_size,
            parent=self,
        )
        self.content_layout.addWidget(self.view, 1)

        self._setup_provider_menu()
        self.add_settings_button(self._open_translator_settings)
        self._connect_signals()
        config_service.add_observer(self)
        self._update_api_state_and_ui()

        logger.debug("OverlayWindow initialized")

    def on_settings_changed(self, key, old_value, new_value):
        """React to changes made in the settings dialogs."""
        if key in API_STATE_SETTINGS:
            self._update_api_state_and_ui()
        elif key == "translator_font_size":
            self.view.set_font_size(new_value)
        elif key == "text_styles":
            self.view.refresh_styles(new_value)
        elif key in ("ui_source_language", "ui_target_language"):
            self._show_saved_languages()

    def _connect_signals(self):
        """Connect all UI signals to their slots."""
        self.view.auto_swap_checkbox.stateChanged.connect(self._on_auto_swap_changed)
        self.view.source_combo.currentIndexChanged.connect(self._save_languages)
        self.view.target_combo.currentIndexChanged.connect(self._save_languages)
        self.view.swap_btn.clicked.connect(self._perform_language_swap)
        self.view.original_text.textChanged.connect(self._on_original_text_changed)
        self.view.translated_text.textChanged.connect(self._update_reader_button_state)
        self.view.mode_combo.currentIndexChanged.connect(self._apply_mode_visibility)
        self.view.edit_styles_btn.clicked.connect(self._open_stylist_settings)
        self.view.translate_btn.clicked.connect(self._on_translate_clicked)
        self.view.reader_mode_btn.clicked.connect(self._on_reader_mode_clicked)
        self.view.clear_original_btn.clicked.connect(self._clear_original_text)
        self.view.copy_original_btn.clicked.connect(self._copy_original_to_clipboard)
        self.view.clear_translated_btn.clicked.connect(self._clear_translated_text)
        self.view.copy_translated_btn.clicked.connect(self._copy_translated_to_clipboard)
        self.view.close_btn.clicked.connect(self.dismiss)
        self.view.close_btn.installEventFilter(self)
        # Install event filter on original_text to capture Ctrl+Enter for translation
        self.view.original_text.installEventFilter(self)

    def _classify_request_error(self, error_message: str) -> tuple[str, bool]:
        """Map backend error text to a short UI status and whether it is a known API issue."""
        err_lower = (error_message or "").lower()

        if "quota" in err_lower:
            return "Quota exceeded", True
        if "rate limit" in err_lower or "429" in err_lower:
            return "Rate limit exceeded", True
        if "timeout" in err_lower:
            return "Request timed out", True
        if "cancel" in err_lower:
            return "Cancelled", True
        if "connection" in err_lower or "network" in err_lower:
            return "Network error", True
        if "server error" in err_lower or "500" in err_lower:
            return "Server error", True
        if "503" in err_lower:
            return "Service unavailable", True

        return "Failed", False

    # --- Settings and API state ---------------------------------------------------

    def _apply_mode_visibility(self):
        """Show the controls of the selected mode (Translate or Style) and the API state."""
        self.view.set_mode_visibility(self.view.mode_combo.currentText(), config_service.get_settings().compact_view)
        self._update_api_state_and_ui()

    def _update_language_controls_visibility(self):
        """Languages are selected by hand only when auto-swap is off."""
        self.view.set_language_controls_visible(not config_service.get_settings().auto_swap_en_ru)

    def _is_api_ready(self) -> tuple[bool, str]:
        """Check the key of the current provider; return (ready, message for the user)."""
        settings = config_service.get_settings()
        provider = APIProvider(settings.api_provider)
        key = getattr(settings, f"{provider.value}_api_key")
        if not key:
            return False, f"{provider.label} API key is not configured"
        if not validate_api_key_format(key, provider.value):
            return False, f"{provider.label} API key format is invalid"
        return True, ""

    def _update_api_state_and_ui(self) -> None:
        """Bring the translate button, status, provider badge and modes in line with the provider and its key."""
        settings = config_service.get_settings()
        provider = APIProvider(settings.api_provider)
        ready, message = self._is_api_ready()

        if ready:
            self.view.restore_translate(settings.compact_view)
            if "API key" in self.view.status_label.text():
                self.view.set_status("", "default")
        else:
            self.view.set_translate_disabled(message, settings.compact_view)
            self.view.set_status(message, "error")

        self.view.set_provider_badge(provider.label, provider.value)
        self.view.set_style_mode_available(is_llm_provider(provider.value))

    def _setup_provider_menu(self):
        """Setup the dropdown menu for the provider badge."""
        menu = QMenu(self.view.provider_badge)
        menu.setObjectName("providerMenu")
        # Translucent and frameless so that QSS controls the look, as in the ComboBox dropdowns
        menu.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        menu.setWindowFlags(menu.windowFlags() | Qt.WindowType.FramelessWindowHint | Qt.WindowType.NoDropShadowWindowHint)

        for provider in APIProvider:
            action = QAction(provider.label, self)
            action.triggered.connect(
                lambda checked=False, value=provider.value: config_service.set_setting("api_provider", value)
            )
            menu.addAction(action)
        self.view.provider_badge.setMenu(menu)

    def _open_stylist_settings(self):
        """Open the main settings dialog on the Stylist tab."""
        self._ui_service.open_settings(tab_title="Stylist")

    # --- Window -------------------------------------------------------------------

    def keyPressEvent(self, event):
        """Handle key press events."""
        if event.key() == Qt.Key.Key_Escape:
            logger.info("Escape key pressed, dismissing overlay")
            self.dismiss()
        else:
            super().keyPressEvent(event)

    def _open_translator_settings(self):
        """Show the translator-specific settings dialog."""
        if self._translator_settings_dialog is None:
            dialog = TranslatorSettingsDialog(self)
            dialog.layout_settings_changed.connect(self._update_layout)
            dialog.destroyed.connect(lambda: setattr(self, "_translator_settings_dialog", None))
            self._translator_settings_dialog = dialog

        self._translator_settings_dialog.show()
        self._translator_settings_dialog.raise_()
        self._translator_settings_dialog.activateWindow()

    def _update_layout(self):
        """Apply the view settings to the whole window."""
        settings = config_service.get_settings()
        self.view.configure(settings.compact_view, settings.overlay_side_buttons_autohide, settings.translator_font_size)
        self._apply_mode_visibility()

    def eventFilter(self, obj, event):
        """Handle events for child widgets, including hover for compact buttons."""
        if obj == self.view.original_text and event.type() == QEvent.Type.KeyPress:
            # Ctrl+Enter starts the translation
            if event.key() == Qt.Key.Key_Return and event.modifiers() == Qt.KeyboardModifier.ControlModifier:
                self._on_translate_clicked()
                return True

        if obj == self.view.close_btn:
            if event.type() == QEvent.Type.Enter:
                self.view.set_close_hovered(True)
            elif event.type() == QEvent.Type.Leave:
                self.view.set_close_hovered(False)

        return super().eventFilter(obj, event)

    def show_overlay(self, original_text: str = "", translated_text: str = "", error_message: str = ""):
        """Show the overlay with specified content."""
        self.view.auto_swap_checkbox.setChecked(config_service.get_settings().auto_swap_en_ru)
        self._update_layout()
        self._update_language_controls_visibility()

        self.view.original_text.setPlainText(original_text)
        self.view.translated_text.setPlainText(translated_text)
        self.view.original_text.moveCursor(QTextCursor.MoveOperation.End)

        if error_message:
            self.view.set_status(self._classify_request_error(error_message)[0], "error")
        else:
            self.view.set_status("Completed" if original_text else "", "default")
        # A missing API key matters more than the result
        self._update_api_state_and_ui()

        self.show_window()
        self.view.original_text.setFocus()

    # --- Text actions -------------------------------------------------------------

    def _copy_to_clipboard(self, text: str, button: QPushButton):
        """Copy text and show it on the button; another program may be holding the clipboard."""
        try:
            pyperclip.copy(text)
        except pyperclip.PyperclipException as e:
            logger.error(f"Failed to copy text: {e}")
            self.view.set_status("Clipboard is busy", "error")
            return
        self.view.show_button_feedback(button)

    def _copy_original_to_clipboard(self):
        self._copy_to_clipboard(self.view.original_text.toPlainText(), self.view.copy_original_btn)

    def _copy_translated_to_clipboard(self):
        self._copy_to_clipboard(self.view.translated_text.toPlainText(), self.view.copy_translated_btn)

    def _clear_original_text(self):
        self._clear_text(self.view.original_text, self.view.clear_original_btn)

    def _clear_translated_text(self):
        self._clear_text(self.view.translated_text, self.view.clear_translated_btn)

    def _clear_text(self, text_edit: QTextEdit, button: QPushButton):
        text_edit.clear()
        self.view.show_button_feedback(button)
        self.view.set_status("")
        self._update_api_state_and_ui()

    def _on_original_text_changed(self):
        """Update detected language label when original text changes."""
        text = self.view.original_text.toPlainText().strip()
        language = detect_language(text) if text else None
        self.view.detected_lang_label.setText(f"Language: {get_language_name(language) if language else '—'}")

    def _update_reader_button_state(self):
        """The reader window needs a translation to show."""
        self.view.reader_mode_btn.setEnabled(bool(self.view.translated_text.toPlainText().strip()))

    def _on_reader_mode_clicked(self):
        self._ui_service.show_reader_window(self.view.translated_text.toPlainText().strip())

    # --- Languages ----------------------------------------------------------------

    def _on_auto_swap_changed(self, state):
        """Persist Auto-swap checkbox state to settings when changed."""
        if config_service.set_setting("auto_swap_en_ru", bool(state)):
            self._update_language_controls_visibility()

    def _save_languages(self):
        """Persist the selected languages; if that fails, return to the saved ones."""
        saved = config_service.update_settings({
            "ui_source_language": self.view.source_combo.currentData(),
            "ui_target_language": self.view.target_combo.currentData(),
        })
        if not saved:
            self._show_saved_languages()

    def _show_saved_languages(self):
        settings = config_service.get_settings()
        self.view.set_language_selection(settings.ui_source_language, settings.ui_target_language)

    def _perform_language_swap(self):
        """Swap the languages. "Auto" cannot be a target, so then only the source changes."""
        source = self.view.source_combo.currentData()
        target = self.view.target_combo.currentData()
        self.view.set_language_selection(source=target, target=target if source == "auto" else source)
        self._save_languages()

    # --- Requests -----------------------------------------------------------------

    def _setup_worker(self, worker_class, *args):
        """Generic method to set up and start a worker in a background thread."""
        worker = worker_class(*args)
        _, thread = start_qt_worker(worker, self._on_translation_finished)

        # Watchdog: if the worker never finishes (e.g. a hung network call),
        # stop its thread after twice the API timeout.
        watchdog_timeout = max(config_service.get_setting("api_timeout") * 2, 60)

        watchdog = QTimer(self)
        watchdog.setSingleShot(True)

        def _stop_thread_after_watchdog_timeout():
            try:
                if not thread.isRunning():
                    return
            except RuntimeError:
                return
            logger.error(f"Watchdog timeout: stopping worker thread after {watchdog_timeout}s")
            thread.quit()
            if not thread.wait(2000):
                logger.error("Worker thread did not stop after watchdog quit; abandoning it")

        def cleanup_watchdog():
            watchdog.deleteLater()

        watchdog.timeout.connect(_stop_thread_after_watchdog_timeout)
        thread.finished.connect(cleanup_watchdog, Qt.ConnectionType.QueuedConnection)
        watchdog.start(watchdog_timeout * 1000)
        return worker, thread

    def _on_translate_clicked(self):
        """Translate or restyle the original text, or cancel the request that is already running."""
        if self._translation_start_time is not None:
            self._cancel_active_request()
            return

        self._update_api_state_and_ui()
        text = self.view.original_text.toPlainText().strip()
        if not text or not self._is_api_ready()[0]:
            return

        self._translation_start_time = time.time()
        self.view.set_status("Request sent", "default")

        if self.view.mode_combo.currentText() == "Style":
            self._start_loading_animation("Styling")
            self._style_worker, self._style_thread = self._setup_worker(
                StyleWorker, text, self.view.style_combo.currentText()
            )
        else:
            self._start_loading_animation("Translating")
            self._translation_worker, self._translation_thread = self._setup_worker(
                TranslationWorker, text, self.view.source_combo.currentData(), self.view.target_combo.currentData()
            )

    def _on_translation_finished(self, success: bool, result: str):
        """Show the result of a background request."""
        if self._translation_start_time is None:
            return  # canceled while the result was already on its way

        elapsed = f"{time.time() - self._translation_start_time:.1f}s"
        self._end_request()

        if not success:
            logger.error(f"Translation failed: {result}")
            status, is_known_error = self._classify_request_error(result)
            self.view.set_status(f"{status} ({elapsed})", "error")
            if not is_known_error:
                QMessageBox.warning(self, "Translation failed", f"Translation error: {result}")
            return

        if not result.strip():
            logger.warning("Model returned empty translation response")
            self.view.translated_text.clear()
            self.view.set_status("Model returned empty response", "error")
            return

        self.view.translated_text.setPlainText(result)
        self.view.set_status(f"Completed in {elapsed}", "default")
        if config_service.get_settings().auto_copy_translated_overlay:
            self._copy_translated_to_clipboard()

    def _end_request(self):
        """Stop the animation and give the button its normal look back."""
        self._translation_start_time = None
        self._loading_timer.stop()
        self._apply_mode_visibility()

    def _cancel_active_request(self):
        """Cancel active translation/style request and restore UI state."""
        translation_worker = getattr(self, "_translation_worker", None)
        translation_thread = getattr(self, "_translation_thread", None)
        style_worker = getattr(self, "_style_worker", None)
        style_thread = getattr(self, "_style_thread", None)

        try:
            translation_running = translation_thread is not None and translation_thread.isRunning()
        except RuntimeError:  # C++ object already deleted
            translation_running = False
        try:
            style_running = style_thread is not None and style_thread.isRunning()
        except RuntimeError:
            style_running = False

        if translation_running or not style_running:
            worker = translation_worker
            thread = translation_thread
        else:
            worker = style_worker
            thread = style_thread

        if worker is not None:
            for signal, handler in (
                (worker.finished, self._on_translation_finished),
            ):
                try:
                    signal.disconnect(handler)
                except (RuntimeError, TypeError):
                    pass

            if hasattr(worker, "request_cancel"):
                try:
                    worker.request_cancel()
                except Exception as e:
                    logger.debug(f"Failed to request worker cancellation: {e}")

        if thread is not None:
            try:
                if thread.isRunning():
                    thread.quit()
            except Exception as e:
                logger.debug(f"Failed to quit worker thread: {e}")

        self._end_request()
        self.view.set_status("Cancelled", "error")

    def shutdown_workers(self):
        """Cancel and wait for all live request worker threads during application shutdown."""
        pairs = (
            (getattr(self, "_translation_worker", None), getattr(self, "_translation_thread", None)),
            (getattr(self, "_style_worker", None), getattr(self, "_style_thread", None)),
        )

        threads = []
        for worker, thread in pairs:
            if worker is not None and hasattr(worker, "request_cancel"):
                try:
                    worker.request_cancel()
                except Exception as e:
                    logger.debug(f"Failed to request worker cancellation during shutdown: {e}")
            try:
                if thread is not None and thread.isRunning():
                    thread.quit()
                    threads.append(thread)
            except RuntimeError:  # C++ object already deleted
                pass

        deadline = time.monotonic() + 5.0
        while any(thread.isRunning() for thread in threads):
            remaining_ms = int((deadline - time.monotonic()) * 1000)
            if remaining_ms <= 0:
                break
            for thread in threads:
                if thread.isRunning():
                    thread.wait(min(100, remaining_ms))

        for thread in threads:
            if thread.isRunning():
                logger.warning("Overlay worker thread did not stop during shutdown")

    def _start_loading_animation(self, text: str):
        """Animate the translate button and the status until the request ends."""
        self._loading_text = text
        self._loading_rotation = 0
        self._loading_timer.start(60)
        self._update_loading_animation()

    def _update_loading_animation(self):
        """One animation step: 15 degrees of rotation, one more dot every 90 degrees."""
        self._loading_rotation = (self._loading_rotation + 15) % 360
        dots = ("." * (self._loading_rotation // 90)).ljust(3)  # fixed width keeps the text from jumping

        if config_service.get_settings().compact_view:
            pixmap = self.view.icon_translation.pixmap(QSize(16, 16)).transformed(
                QTransform().rotate(self._loading_rotation), Qt.TransformationMode.SmoothTransformation
            )
            self.view.translate_btn.setIcon(QIcon(pixmap))
        else:
            self.view.translate_btn.setText(f"  {self._loading_text}{dots}")

        self.view.status_label.setText(f"Request sent{dots}")

    def dismiss(self) -> None:
        """Hide the overlay together with its settings dialog."""
        if self._translator_settings_dialog:
            self._translator_settings_dialog.close()
        super().dismiss()

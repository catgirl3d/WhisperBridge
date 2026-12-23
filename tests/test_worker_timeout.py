"""
Unit tests for worker lifecycle, cancellation, and watchdog functionality.
Includes integration tests for Watchdog timer and Qt signals using pytest-qt.
Run with: python -m pytest tests/test_worker_timeout.py -v
"""

import threading
import time

import pyperclip
import pytest
from unittest.mock import Mock

import shiboken6
from PySide6.QtCore import QMetaObject, QObject, Qt, QTimer, Signal, Slot
from PySide6.QtTest import QSignalSpy

from whisperbridge.services.config_service import config_service
from whisperbridge.services.translation_service import TranslationService
from whisperbridge.ui_qt.overlay_window import OverlayWindow
from whisperbridge.ui_qt.workers import (
    ApiTestWorker,
    BaseWorker,
    CaptureOcrTranslateWorker,
    StyleWorker,
    TranslationWorker,
    start_qt_worker,
)


class ManualCompletionWorker(BaseWorker):
    """Test-only worker for setup and cleanup without translation execution."""

    def __init__(self, result="result", error_message="Some error"):
        super().__init__()
        self.result = result
        self.error_message = error_message

    def run(self):
        pass

    @Slot()
    def complete_success(self):
        self.finished.emit(True, self.result)

    @Slot()
    def complete_error(self):
        self.finished.emit(False, self.error_message)

    @Slot()
    def complete_both(self):
        self.finished.emit(False, self.error_message)


class ShutdownWorker(QObject):
    """Worker that exits only after observing the real cancellation request."""

    finished = Signal()

    def __init__(self):
        super().__init__()
        self._cancel_requested = False
        self.started = threading.Event()

    def request_cancel(self):
        self._cancel_requested = True

    def run(self):
        self.started.set()
        while not self._cancel_requested:
            time.sleep(0.01)
        self.finished.emit()


class CancellableCompletionWorker(BaseWorker):
    """Test worker that remains active until cancellation is requested."""

    def __init__(self):
        super().__init__()
        self.started = threading.Event()
        self._completed = False

    def run(self):
        self.started.set()
        while not self._cancel_requested:
            time.sleep(0.005)
        if not self._completed:
            self.finished.emit(True, "cancelled")

    @Slot()
    def complete_success(self):
        self._completed = True
        self._cancel_requested = True
        self.finished.emit(True, "completed")


# --- Qt Integration Tests ---

class TestQtIntegration:
    """Integration tests requiring Qt event loop."""

    @pytest.fixture(autouse=True)
    def mock_qmessagebox(self, mocker):
        """Mock QMessageBox to prevent blocking dialogs and crashes in tests."""
        mock_warn = mocker.patch('PySide6.QtWidgets.QMessageBox.warning')
        yield mock_warn

    @pytest.fixture
    def overlay(self, qtbot, mocker):
        """Real overlay; threads it leaves running are stopped, or Qt would abort the whole test run."""
        threads = []

        def start_and_remember(worker, on_finished=None):
            worker, thread = start_qt_worker(worker, on_finished)
            threads.append(thread)
            return worker, thread

        mocker.patch("whisperbridge.ui_qt.overlay_window.start_qt_worker", start_and_remember)
        window = OverlayWindow(Mock())
        window._update_layout()
        qtbot.addWidget(window)
        yield window
        for thread in threads:
            if shiboken6.isValid(thread):
                thread.quit()
                thread.wait(1000)

    def test_font_size_changed_in_the_dialog_is_applied_at_once(self, overlay):
        """Both text fields follow the setting: at creation and while the window is open."""
        assert overlay.view.original_text.font().pointSize() == config_service.get_settings().translator_font_size

        overlay._open_translator_settings()
        overlay._translator_settings_dialog.translator_font_size_spinbox.setValue(20)

        for text_edit in (overlay.view.original_text, overlay.view.translated_text):
            assert text_edit.font().pointSize() == 20
            assert text_edit.document().defaultFont().pointSize() == 20

    # --- Worker Thread Lifecycle Tests ---

    def test_shutdown_workers_cancels_current_style_worker_after_translation_completion(self, qtbot, overlay):
        """Shutdown must cancel the live style worker, not a completed translation worker."""
        translation_worker, translation_thread = overlay._setup_worker(CancellableCompletionWorker)
        overlay._translation_worker = translation_worker
        overlay._translation_thread = translation_thread
        assert translation_worker.started.wait(1.0)

        with qtbot.waitSignal(translation_thread.finished, timeout=1000):
            translation_worker.complete_success()

        # The stale completed pair stays in the fields but is inert: shutdown
        # must cancel the new live style pair instead of the finished one.
        style_worker, style_thread = overlay._setup_worker(CancellableCompletionWorker)
        overlay._style_worker = style_worker
        overlay._style_thread = style_thread
        assert style_worker.started.wait(1.0)

        overlay.shutdown_workers()

        # Cancelling the stale worker too is harmless; what matters is that
        # the live style pair received cancellation and both threads stopped.
        assert style_worker._cancel_requested is True
        assert style_thread.isFinished()

    def test_shutdown_workers_waits_after_request_cancel(self, qtbot, overlay):
        """Shutdown waits for a thread even when request cancellation already cleared the marker."""
        worker, thread = overlay._setup_worker(CancellableCompletionWorker)
        overlay._translation_worker = worker
        overlay._translation_thread = thread
        assert worker.started.wait(1.0)
        overlay._translation_start_time = time.monotonic()

        overlay._cancel_active_request()
        assert overlay._translation_start_time is None
        overlay.shutdown_workers()

        assert thread.isFinished()

    def test_shutdown_workers_cancels_both_live_pairs(self, qtbot, overlay):
        """If translation and style pairs are both live, both workers get cancelled."""
        translation_worker, translation_thread = overlay._setup_worker(CancellableCompletionWorker)
        style_worker, style_thread = overlay._setup_worker(CancellableCompletionWorker)
        overlay._translation_worker = translation_worker
        overlay._translation_thread = translation_thread
        overlay._style_worker = style_worker
        overlay._style_thread = style_thread
        assert translation_worker.started.wait(1.0)
        assert style_worker.started.wait(1.0)

        overlay.shutdown_workers()

        assert translation_worker._cancel_requested is True
        assert style_worker._cancel_requested is True
        assert translation_thread.isFinished()
        assert style_thread.isFinished()

    def test_qt_app_shutdown_cancels_and_joins_worker(self, qapp, mocker):
        """Shutdown cancels a real worker and waits for its QThread to finish."""
        from whisperbridge.ui_qt.app import QtApp

        mocker.patch("whisperbridge.ui_qt.app.get_api_manager", return_value=Mock())
        app = QtApp()
        worker = ShutdownWorker()
        thread, _ = app.create_and_run_worker(worker, lambda: None)

        assert worker.started.wait(1.0)
        started_at = time.monotonic()
        app.shutdown()
        elapsed = time.monotonic() - started_at

        assert elapsed < 5.5
        assert worker._cancel_requested is True
        assert thread.isFinished()

    def test_qt_app_shutdown_runs_every_step_once_even_if_one_fails(self, qapp, mocker):
        from whisperbridge.ui_qt.app import QtApp

        steps = []

        def stop_hotkeys():
            steps.append("hotkeys")
            raise RuntimeError("listener is gone")

        mocker.patch("whisperbridge.ui_qt.app.get_api_manager").return_value.shutdown = lambda: steps.append("api")
        app = QtApp()
        app.services = Mock(stop_hotkeys=stop_hotkeys)
        app.services.ui_service.shutdown_ui = lambda: steps.append("windows")

        app.shutdown()
        app.shutdown()

        assert steps == ["hotkeys", "windows", "api"]

    def test_watchdog_cleanup_on_success(self, qtbot, overlay):
        """Verify watchdog cleanup after a manual successful completion."""
        timers_before = len(overlay.findChildren(QTimer))
        worker, thread = overlay._setup_worker(ManualCompletionWorker, "Translated text")
        
        with qtbot.waitSignal(thread.finished, timeout=1000):
            assert QMetaObject.invokeMethod(worker, "complete_success", Qt.QueuedConnection)
        
        qtbot.waitUntil(lambda: len(overlay.findChildren(QTimer)) == timers_before, timeout=1000)

    def test_watchdog_cleanup_on_error(self, qtbot, overlay):
        """Verify watchdog cleanup after a manual worker error."""
        timers_before = len(overlay.findChildren(QTimer))
        worker, thread = overlay._setup_worker(ManualCompletionWorker, "result", "Some error")
        
        with qtbot.waitSignal(thread.finished, timeout=1000):
            assert QMetaObject.invokeMethod(worker, "complete_error", Qt.QueuedConnection)

        qtbot.waitUntil(lambda: len(overlay.findChildren(QTimer)) == timers_before, timeout=1000)

    def test_second_click_cancels_active_request(self, qtbot, overlay, mocker):
        """Second click should cancel the active request and restore button state."""
        mocker.patch.object(overlay, "_is_api_ready", return_value=(True, ""))

        started = threading.Event()
        release = threading.Event()

        def blocking_translate(*_args, **_kwargs):
            started.set()
            release.wait(5)
            return Mock(success=True, translated_text="late")

        mock_service = Mock()
        mock_service.translate_text = Mock(side_effect=blocking_translate)
        mocker.patch(
            'whisperbridge.services.translation_service.get_translation_service',
            return_value=mock_service,
        )

        overlay.view.original_text.setPlainText("hello")
        overlay._on_translate_clicked()
        assert started.wait(1.0)

        assert overlay._translation_start_time is not None
        assert overlay.view.translate_btn.isEnabled() is True

        overlay._on_translate_clicked()
        release.set()
        qtbot.wait(50)

        assert overlay._translation_start_time is None
        assert overlay.view.translate_btn.isEnabled() is True
        assert "cancel" in overlay.view.status_label.text().lower()

    @pytest.fixture
    def ready_overlay(self, overlay, mocker):
        """Overlay with a configured key; requests are recorded instead of being started."""
        config_service.update_settings({"openai_api_key": "sk-" + "a" * 48})
        overlay.setup_worker = mocker.patch.object(overlay, "_setup_worker", return_value=(Mock(), Mock()))
        overlay.view.original_text.setPlainText("hello")
        return overlay

    def test_translate_click_starts_translation_worker_with_selected_languages(self, ready_overlay):
        """Translate mode should pass the current source and target languages to TranslationWorker."""
        ready_overlay.view.set_language_selection("en", "ru")

        ready_overlay.view.translate_btn.click()

        ready_overlay.setup_worker.assert_called_once_with(TranslationWorker, "hello", "en", "ru")
        assert ready_overlay.view.status_label.text().startswith("Request sent")
        assert ready_overlay.view.translate_btn.text().startswith("  Translating")
        assert ready_overlay._loading_timer.isActive()

    def test_translate_click_starts_style_worker_with_selected_style(self, ready_overlay):
        """Style mode should pass the currently selected style name to StyleWorker."""
        view = ready_overlay.view
        view.mode_combo.setCurrentText("Style")
        view.style_combo.setCurrentText("Friendly")

        view.translate_btn.click()
        ready_overlay.setup_worker.assert_called_once_with(StyleWorker, "hello", "Friendly")
        assert view.translate_btn.text().startswith("  Styling")

        ready_overlay._on_translation_finished(True, "hi there")
        assert view.translate_btn.text() == "  Style"
        assert not ready_overlay._loading_timer.isActive()

    def test_ctrl_enter_starts_the_request_and_plain_enter_does_not(self, qtbot, ready_overlay):
        qtbot.keyClick(ready_overlay.view.original_text, Qt.Key.Key_Return)
        ready_overlay.setup_worker.assert_not_called()

        qtbot.keyClick(ready_overlay.view.original_text, Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier)
        ready_overlay.setup_worker.assert_called_once()

    def test_translate_click_without_a_key_starts_nothing(self, ready_overlay):
        config_service.update_settings({"openai_api_key": None})

        ready_overlay.view.translate_btn.click()

        ready_overlay.setup_worker.assert_not_called()
        assert ready_overlay.view.status_label.text() == "OpenAI API key is not configured"

    @pytest.mark.parametrize("compact", [True, False])
    def test_loading_animation_shows_progress(self, ready_overlay, compact):
        """Compact view rotates the icon, the full one adds dots to the text; both update the status."""
        config_service.update_settings({"compact_view": compact})
        ready_overlay._update_layout()
        view = ready_overlay.view

        view.translate_btn.click()
        icon, text = view.translate_btn.icon().cacheKey(), view.translate_btn.text()
        for _ in range(6):
            ready_overlay._update_loading_animation()

        assert view.status_label.text() == "Request sent.  "
        assert (view.translate_btn.icon().cacheKey() != icon) is compact
        assert (view.translate_btn.text() != text) is not compact

    def test_result_that_arrives_after_cancel_is_ignored(self, ready_overlay):
        view = ready_overlay.view
        view.translate_btn.click()
        view.translate_btn.click()
        assert view.status_label.text() == "Cancelled"

        ready_overlay._on_translation_finished(True, "late result")

        assert view.translated_text.toPlainText() == ""
        assert view.status_label.text() == "Cancelled"

    def test_empty_response_is_not_reported_as_completed(self, ready_overlay):
        ready_overlay.view.translate_btn.click()

        ready_overlay._on_translation_finished(True, "  ")

        assert ready_overlay.view.status_label.text() == "Model returned empty response"

    @pytest.mark.parametrize("api_timeout,expected_watchdog", [
        (10, 60),   # api_timeout=10 -> watchdog=max(20,60)=60
        (30, 60),   # api_timeout=30 -> watchdog=max(60,60)=60
        (60, 120),  # api_timeout=60 -> watchdog=max(120,60)=120
    ])
    def test_watchdog_waits_twice_the_api_timeout(self, qtbot, overlay, mocker, api_timeout, expected_watchdog):
        config_service.update_settings({"api_timeout": api_timeout})
        
        # Patch QTimer.start to capture the timeout value
        mock_start = mocker.patch('whisperbridge.ui_qt.overlay_window.QTimer.start')
        worker, thread = overlay._setup_worker(ManualCompletionWorker)
        
        # Verify QTimer.start was called with expected timeout (in ms)
        assert mock_start.called
        actual_timeout_ms = mock_start.call_args[0][0]
        expected_timeout_ms = expected_watchdog * 1000
        assert actual_timeout_ms == expected_timeout_ms, \
            f"api_timeout={api_timeout}, expected watchdog={expected_watchdog}s, got {actual_timeout_ms/1000}s"
        
        # Cleanup
        with qtbot.waitSignal(thread.finished, timeout=1000):
            assert QMetaObject.invokeMethod(worker, "complete_success", Qt.QueuedConnection)

    def test_watchdog_stops_the_thread_of_a_request_that_never_ends(self, qtbot, overlay):
        timers_before = set(overlay.findChildren(QTimer))
        _, thread = overlay._setup_worker(ManualCompletionWorker)
        (watchdog,) = set(overlay.findChildren(QTimer)) - timers_before

        with qtbot.waitSignal(thread.finished, timeout=1000):
            watchdog.timeout.emit()

    def test_known_error_status_from_finished_signal(self, overlay, mock_qmessagebox):
        """Known API errors should keep their status from the sole finished signal."""
        overlay._is_api_ready = Mock(return_value=(True, ""))
        overlay._translation_start_time = time.time() - 0.1
        error_message = "quota exceeded: billing limit reached"

        overlay._on_translation_finished(False, error_message)

        assert "quota exceeded" in overlay.view.status_label.text().lower()
        mock_qmessagebox.assert_not_called()

    def test_unknown_error_popup_is_shown_once_from_finished_signal(self, overlay, mock_qmessagebox):
        """Unknown errors should surface one popup from the sole finished signal."""
        overlay._is_api_ready = Mock(return_value=(True, ""))
        overlay._translation_start_time = time.time() - 0.1
        error_message = "unexpected translator explosion"

        overlay._on_translation_finished(False, error_message)

        assert "failed" in overlay.view.status_label.text().lower()
        mock_qmessagebox.assert_called_once_with(
            overlay,
            "Translation failed",
            f"Translation error: {error_message}",
        )

    def test_successful_finished_updates_translation_and_completion_status(self, overlay, mock_qmessagebox):
        """Successful completion should populate translated text and show completion timing."""
        overlay._translation_start_time = time.time() - 0.1

        overlay._on_translation_finished(True, "Hola")

        assert overlay.view.translated_text.toPlainText() == "Hola"
        assert overlay.view.status_label.text().startswith("Completed in ")
        assert overlay._translation_start_time is None
        mock_qmessagebox.assert_not_called()

    @pytest.mark.parametrize("auto_copy", [True, False])
    def test_successful_finished_uses_current_auto_copy_setting(self, overlay, mocker, auto_copy):
        """Successful results use the current settings object for auto-copy."""
        config_service.update_settings({"auto_copy_translated_overlay": auto_copy})
        copy_text = mocker.patch("whisperbridge.ui_qt.overlay_window.pyperclip.copy")
        overlay._translation_start_time = time.time()

        overlay._on_translation_finished(True, "Hola")

        assert copy_text.call_args_list == ([mocker.call("Hola")] if auto_copy else [])

    def test_busy_clipboard_is_reported_and_keeps_the_translation(self, overlay, mocker):
        config_service.update_settings({"auto_copy_translated_overlay": True})
        mocker.patch(
            "whisperbridge.ui_qt.overlay_window.pyperclip.copy", side_effect=pyperclip.PyperclipException("locked")
        )
        overlay._translation_start_time = time.time()

        overlay._on_translation_finished(True, "Hola")

        assert overlay.view.translated_text.toPlainText() == "Hola"
        assert overlay.view.status_label.text() == "Clipboard is busy"

    # --- Memory Leak Tests ---

    def test_no_worker_leak(self, qtbot, overlay):
        """Verify each manually completed worker is destroyed after cleanup."""
        workers_and_threads = []
        destroyed_spies = []

        for i in range(10):
            worker, thread = overlay._setup_worker(ManualCompletionWorker)
            workers_and_threads.append((worker, thread))
            destroyed_spy = QSignalSpy(worker.destroyed)
            destroyed_spies.append(destroyed_spy)
            with qtbot.waitSignal(thread.finished, timeout=1000):
                assert QMetaObject.invokeMethod(worker, "complete_success", Qt.QueuedConnection)
            qtbot.waitUntil(lambda: destroyed_spy.count() == 1, timeout=1000)

        assert all(spy.count() == 1 for spy in destroyed_spies)

    def test_no_thread_leak(self, qtbot, overlay):
        """Verify each created thread is naturally destroyed after completion."""
        threads_and_spies = []

        for i in range(10):
            worker, thread = overlay._setup_worker(ManualCompletionWorker)
            destroyed_spy = QSignalSpy(thread.destroyed)
            threads_and_spies.append((thread, destroyed_spy))
            with qtbot.waitSignal(thread.finished, timeout=1000):
                assert QMetaObject.invokeMethod(worker, "complete_success", Qt.QueuedConnection)
            qtbot.waitUntil(lambda: destroyed_spy.count() == 1, timeout=1000)

        assert all(spy.count() == 1 for _, spy in threads_and_spies)

    # --- Additional Coverage Tests ---

    def test_translation_worker_empty_response(self, qtbot, mocker):
        """Test TranslationWorker handles empty API response."""
        mock_service = Mock()
        mock_service.translate_text = Mock(return_value=Mock(success=True, translated_text=None))

        mocker.patch('whisperbridge.services.translation_service.get_translation_service', return_value=mock_service)
        worker = TranslationWorker("Hello", "en", "es")
        finished_spy = QSignalSpy(worker.finished)
        worker.run()
        assert finished_spy.count() == 1
        assert finished_spy.at(0)[0] is True
        assert finished_spy.at(0)[1] == ""

    def test_translation_worker_service_error(self, qtbot, mocker):
        """Test TranslationWorker handles service errors."""
        mock_service = Mock()
        mock_service.translate_text = Mock(side_effect=Exception("Service unavailable"))

        mocker.patch('whisperbridge.services.translation_service.get_translation_service', return_value=mock_service)
        worker = TranslationWorker("Hello", "en", "es")
        finished_spy = QSignalSpy(worker.finished)
        worker.run()
        assert finished_spy.count() == 1
        assert finished_spy.at(0) == [False, "Service unavailable"]

    def test_style_worker_empty_response(self, qtbot, mocker):
        """Test StyleWorker handles empty API response."""
        mock_service = Mock()
        mock_service.style_text = Mock(return_value=Mock(success=True, translated_text=None))

        mocker.patch('whisperbridge.services.translation_service.get_translation_service', return_value=mock_service)
        worker = StyleWorker("Raw", "Formal")
        finished_spy = QSignalSpy(worker.finished)
        worker.run()
        assert finished_spy.count() == 1
        assert finished_spy.at(0)[0] is True
        assert finished_spy.at(0)[1] == ""

    def test_style_worker_service_error(self, qtbot, mocker):
        """Test StyleWorker handles service errors."""
        mock_service = Mock()
        mock_service.style_text = Mock(side_effect=Exception("Service unavailable"))

        mocker.patch('whisperbridge.services.translation_service.get_translation_service', return_value=mock_service)
        worker = StyleWorker("Raw", "Formal")
        finished_spy = QSignalSpy(worker.finished)
        worker.run()
        assert finished_spy.count() == 1
        assert finished_spy.at(0) == [False, "Service unavailable"]


class TestCaptureOcrTranslateWorker:
    """Tests for CaptureOcrTranslateWorker."""

    @pytest.fixture
    def mock_services(self, mocker):
        """Mock OCR, translation, and notification service boundaries."""
        ocr_service = Mock()
        ocr_service.process_image.return_value = Mock(
            text="original", success=True, error_message=None
        )
        translation_service = Mock(spec=TranslationService, is_available=True)
        translation_service.translate_text.return_value = Mock(
            success=True, translated_text="translated"
        )
        notification_service = Mock()
        mocker.patch(
            'whisperbridge.ui_qt.workers.get_ocr_service', return_value=ocr_service
        )
        mocker.patch(
            'whisperbridge.ui_qt.workers.get_translation_service',
            return_value=translation_service,
        )
        mocker.patch(
            'whisperbridge.ui_qt.workers.get_notification_service',
            return_value=notification_service,
        )
        mocker.patch(
            'whisperbridge.ui_qt.workers.config_service.get_settings',
            return_value=Mock(ui_source_language="auto", ui_target_language="uk"),
        )

        yield ocr_service, translation_service, notification_service

    def test_capture_ocr_worker_with_image(self, mock_services):
        """Test worker processes pre-captured image."""
        ocr_service, translation_service, _ = mock_services
        image = Mock()

        worker = CaptureOcrTranslateWorker(image=image)
        worker.run()

        ocr_service.process_image.assert_called_once()
        request = ocr_service.process_image.call_args.args[0]
        assert request.image is image
        translation_service.translate_text.assert_called_once_with(
            "original", ui_source_lang="auto", ui_target_lang="uk"
        )

    def test_capture_ocr_worker_success_signals(self, qtbot, mock_services):
        """Test worker emits finished payload for successful OCR path."""
        _, _, notification_service = mock_services

        worker = CaptureOcrTranslateWorker(image=Mock())
        finished_spy = QSignalSpy(worker.finished)
        worker.run()

        assert finished_spy.count() == 1
        assert finished_spy.at(0)[2] == "ocr"
        notification_service.info.assert_called_once_with(
            "OCR completed. Translating...", title="WhisperBridge"
        )

    def test_capture_ocr_worker_preserves_ocr_failure_contract(self, mock_services):
        """OCR failures emit the original text/translation/error tuple."""
        ocr_service, _, _ = mock_services
        ocr_service.process_image.return_value = Mock(
            text="", success=False, error_message="vision failed"
        )

        worker = CaptureOcrTranslateWorker(image=Mock())
        finished_spy = QSignalSpy(worker.finished)
        worker.run()

        assert finished_spy.count() == 1
        assert finished_spy.at(0) == ["", "", "ocr", "vision failed"]

    def test_capture_ocr_worker_reports_unavailable_translation(self, mock_services):
        """A missing translation service preserves the OCR result and error."""
        ocr_service, translation_service, _ = mock_services
        translation_service.is_available = False

        worker = CaptureOcrTranslateWorker(image=Mock())
        finished_spy = QSignalSpy(worker.finished)
        worker.run()

        assert finished_spy.at(0) == ["original", "", "ocr", "Translation service not configured"]
        translation_service.translate_text.assert_not_called()

    def test_capture_ocr_worker_cancel(self, mock_services, mocker):
        """Test worker respects cancel request."""
        ocr_service, _, _ = mock_services
        worker = CaptureOcrTranslateWorker(image=Mock())
        worker.request_cancel()

        finished_spy = QSignalSpy(worker.finished)
        worker.run()

        ocr_service.process_image.assert_not_called()
        assert finished_spy.count() == 1
        assert finished_spy.at(0) == ["", "", "", ""]

    def test_capture_ocr_worker_requires_image(self):
        """Worker constructor must reject missing image input."""
        with pytest.raises(ValueError, match="image is required"):
            CaptureOcrTranslateWorker(image=None)

    def test_processing_error_preserves_overlay_error_payload(self, mock_services):
        """Processing failures inside OCR keep the existing overlay error payload."""
        ocr_service, _, _ = mock_services
        ocr_service.process_image.side_effect = Exception("processing exploded")

        worker = CaptureOcrTranslateWorker(image=Mock())
        finished_spy = QSignalSpy(worker.finished)

        worker.run()

        assert finished_spy.at(0) == [
            "Processing error",
            "",
            "ocr",
            "processing exploded",
        ]

    def test_external_ocr_crash_emits_infrastructure_error_payload(self, mock_services, mocker):
        """A failure acquiring the OCR service uses the notification-only payload."""
        get_ocr_service_mock = mocker.patch(
            "whisperbridge.ui_qt.workers.get_ocr_service",
            side_effect=Exception("ocr service unavailable"),
        )
        worker = CaptureOcrTranslateWorker(image=Mock())
        finished_spy = QSignalSpy(worker.finished)

        worker.run()

        get_ocr_service_mock.assert_called_once_with()
        assert finished_spy.at(0) == ["", "", "", "ocr service unavailable"]

    def test_cancel_during_recognition_discards_the_result(self, mock_services):
        """The user cancels while the OCR request is on its way: nothing may be translated into a window."""
        ocr_service, _, _ = mock_services
        worker = CaptureOcrTranslateWorker(image=Mock())
        finished_spy = QSignalSpy(worker.finished)

        def cancel_while_running(_request):
            worker.request_cancel()
            return Mock(text="late text", success=True, error_message=None)

        ocr_service.process_image.side_effect = cancel_while_running
        worker.run()

        assert finished_spy.count() == 1
        assert finished_spy.at(0) == ["", "", "", ""]


class TestApiTestWorker:
    """Tests for ApiTestWorker."""
    
    def test_api_test_worker_no_models(self, qtbot, mocker):
        """Test API test worker handles no models available."""
        # Patch where the function is imported and used, not where it's defined
        mock_get_api = mocker.patch('whisperbridge.ui_qt.workers.get_api_manager')
        mock_api = Mock()
        mock_api.is_initialized.return_value = True
        mock_api.get_available_models_sync.return_value = ([], 'api')
        mock_get_api.return_value = mock_api
        
        worker = ApiTestWorker("openai", "valid-key", "free")
        finished_spy = QSignalSpy(worker.finished)
        
        worker.run()
        
        assert finished_spy.count() == 1
        assert finished_spy.at(0) == [False, "No models available for this API key"]
    
    def test_api_test_worker_unconfigured(self, qtbot, mocker):
        """Test API test worker handles unconfigured provider."""
        # Patch where the function is imported and used, not where it's defined
        mock_get_api = mocker.patch('whisperbridge.ui_qt.workers.get_api_manager')
        mock_api = Mock()
        mock_api.is_initialized.return_value = False
        mock_api.get_available_models_sync.return_value = ([], 'unconfigured')
        mock_get_api.return_value = mock_api
        
        worker = ApiTestWorker("openai", "valid-key", "free")
        finished_spy = QSignalSpy(worker.finished)
        
        worker.run()
        
        assert finished_spy.count() == 1
        assert finished_spy.at(0) == [False, "API error or invalid key"]

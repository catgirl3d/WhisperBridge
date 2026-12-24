"""Background workers: their threads, cancellation and results, alone and in the translator window."""

import threading
import time
from types import SimpleNamespace

import pyperclip
import pytest
from unittest.mock import Mock

import shiboken6
from PySide6.QtCore import QMetaObject, QObject, Qt, Signal, Slot
from PySide6.QtTest import QSignalSpy
from PySide6.QtWidgets import QMessageBox

from whisperbridge.core.api_manager.errors import APIError, APIErrorType
from whisperbridge.services.config_service import config_service
from whisperbridge.services.ocr_service import OCRResult
from whisperbridge.services.translation_service import TranslationResponse, TranslationService
from whisperbridge.ui_qt.overlay_window import OverlayWindow
from whisperbridge.ui_qt.workers import (
    ApiTestWorker,
    CaptureOcrTranslateWorker,
    StyleWorker,
    TranslationWorker,
    start_qt_worker,
)


class ManualCompletionWorker(QObject):
    """Test-only worker for setup and cleanup without translation execution."""

    finished = Signal(str, object)

    def run(self):
        pass

    @Slot()
    def complete_success(self):
        self.finished.emit("result", None)


class UncancellableWorker(QObject):
    """Like the workers of the settings dialog: has no request_cancel, ends when its network call returns."""

    finished = Signal()

    def __init__(self):
        super().__init__()
        self.started = threading.Event()

    def run(self):
        self.started.set()
        time.sleep(0.2)
        self.finished.emit()


class CancellableCompletionWorker(QObject):
    """Test worker that remains active until cancellation is requested."""

    finished = Signal(str, object)

    def __init__(self):
        super().__init__()
        self.started = threading.Event()
        self._cancel_requested = False

    def request_cancel(self):
        self._cancel_requested = True

    def run(self):
        self.started.set()
        while not self._cancel_requested:
            time.sleep(0.005)
        self.finished.emit("cancelled", None)


# --- Qt Integration Tests ---

class TestQtIntegration:
    """Integration tests requiring Qt event loop."""

    @pytest.fixture
    def overlay(self, qtbot):
        """Real overlay; threads it leaves running are stopped, or Qt would abort the whole test run."""
        threads = []

        def create_and_run_worker(worker, on_finished):
            worker, thread = start_qt_worker(worker, on_finished)
            threads.append(thread)
            return thread, worker

        window = OverlayWindow(Mock(app=Mock(create_and_run_worker=create_and_run_worker)))
        window._update_layout()
        qtbot.addWidget(window)
        yield window
        for thread in threads:
            if shiboken6.isValid(thread):
                thread.quit()
                thread.wait(6000)

    def test_font_size_changed_in_the_dialog_is_applied_at_once(self, overlay):
        """Both text fields follow the setting: at creation and while the window is open."""
        assert overlay.view.original_text.font().pointSize() == config_service.get_settings().translator_font_size

        overlay._open_translator_settings()
        overlay._translator_settings_dialog.translator_font_size_spinbox.setValue(20)

        for text_edit in (overlay.view.original_text, overlay.view.translated_text):
            assert text_edit.font().pointSize() == 20
            assert text_edit.document().defaultFont().pointSize() == 20

    # --- Worker Thread Lifecycle Tests ---

    def test_closing_the_app_stops_the_request_of_the_translator_window(self, qtbot, mocker):
        from whisperbridge.ui_qt.app import QtApp

        mocker.patch("whisperbridge.ui_qt.app.get_api_manager")
        app = QtApp()
        window = OverlayWindow(Mock(app=app))
        qtbot.addWidget(window)
        worker = window._setup_worker(CancellableCompletionWorker)
        thread = worker.thread()
        assert worker.started.wait(1.0)

        app.shutdown()

        assert worker._cancel_requested is True
        assert thread.isFinished()

    def test_late_answer_of_a_cancelled_request_is_not_taken_for_the_next_one(
        self, qtbot, overlay, mocker
    ):
        """The network call of a cancelled request goes on while the next one is already running."""
        config_service.update_settings({"openai_api_key": "sk-" + "a" * 48})
        started = {"one": threading.Event(), "two": threading.Event()}
        release = {"one": threading.Event(), "two": threading.Event()}

        def translate(text, **_):
            started[text].set()
            release[text].wait(5)
            return TranslationResponse(success=True, translated_text=f"{text} translated")

        service = mocker.patch("whisperbridge.ui_qt.workers.get_translation_service").return_value
        service.translate_text = translate
        view = overlay.view

        view.original_text.setPlainText("one")
        view.translate_btn.click()
        assert started["one"].wait(1.0)
        clicked_at = time.monotonic()
        view.translate_btn.click()
        assert time.monotonic() - clicked_at < 0.5  # the window must not wait for the network
        view.original_text.setPlainText("two")
        view.translate_btn.click()
        assert started["two"].wait(1.0)

        release["one"].set()
        qtbot.wait(200)
        assert view.translated_text.toPlainText() == ""
        assert view.status_label.text().startswith("Request sent")

        release["two"].set()
        qtbot.waitUntil(lambda: view.translated_text.toPlainText() == "two translated", timeout=2000)
        assert overlay.findChildren(QMessageBox) == []

    @pytest.fixture
    def running_request(self, overlay, mocker):
        """The window waits for the translation of "old text"; set the returned event to let the answer come."""
        config_service.update_settings({"openai_api_key": "sk-" + "a" * 48})
        started, release = threading.Event(), threading.Event()

        def translate(_text, **_):
            started.set()
            release.wait(5)
            return TranslationResponse(success=True, translated_text="old translation")

        service = mocker.patch("whisperbridge.ui_qt.workers.get_translation_service").return_value
        service.translate_text = translate
        overlay.show_overlay("old text", "")
        overlay.view.translate_btn.click()
        assert started.wait(1.0)
        yield release
        release.set()

    @pytest.mark.parametrize(
        ("result", "status"),
        [
            (("new text", "new translation"), "Completed"),
            (("", "", APIError(APIErrorType.TIMEOUT, "details")), "Request timed out"),
        ],
    )
    def test_answer_for_the_previous_text_does_not_appear_next_to_a_new_result(
        self, qtbot, overlay, running_request, result, status
    ):
        """OCR and copy-translate reuse a window in which the user may have just pressed Translate."""
        thread, view = overlay._worker.thread(), overlay.view

        overlay.show_overlay(*result)
        running_request.set()
        assert thread.wait(2000)
        qtbot.wait(50)

        assert (view.original_text.toPlainText(), view.translated_text.toPlainText()) == result[:2]
        assert view.status_label.text() == status
        assert view.translate_btn.text() == "  Translate"
        assert not overlay._loading_timer.isActive()

    def test_reopened_window_still_gets_the_answer(self, qtbot, overlay, running_request):
        overlay.dismiss()
        overlay.show_overlay()

        running_request.set()

        qtbot.waitUntil(lambda: overlay.view.translated_text.toPlainText() == "old translation", timeout=2000)

    def test_cancel_at_the_moment_the_request_finishes(self, qtbot, overlay):
        """The worker has finished, but the window has not heard of the result yet."""
        overlay._translation_start_time = time.time()
        overlay._worker = worker = overlay._setup_worker(ManualCompletionWorker)
        thread = worker.thread()
        QMetaObject.invokeMethod(worker, "complete_success", Qt.QueuedConnection)
        assert thread.wait(1000)

        overlay._on_translate_clicked()
        qtbot.wait(50)

        assert overlay.view.status_label.text() == "Cancelled"
        assert overlay.view.translated_text.toPlainText() == ""

    def test_qt_app_shutdown_waits_for_a_worker_that_cannot_be_cancelled(self, qapp, mocker):
        from whisperbridge.ui_qt.app import QtApp

        mocker.patch("whisperbridge.ui_qt.app.get_api_manager", return_value=Mock())
        app = QtApp()
        worker = UncancellableWorker()
        thread, _ = app.create_and_run_worker(worker, lambda: None)

        assert worker.started.wait(1.0)
        app.shutdown()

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

    def test_second_click_cancels_active_request(self, qtbot, overlay, mocker):
        """Second click should cancel the active request and restore button state."""
        mocker.patch.object(overlay, "_is_api_ready", return_value=(True, ""))

        started = threading.Event()
        release = threading.Event()

        def blocking_translate(*_args, **_kwargs):
            started.set()
            release.wait(5)
            return TranslationResponse(success=True, translated_text="late")

        mock_service = Mock()
        mock_service.translate_text = Mock(side_effect=blocking_translate)
        mocker.patch(
            'whisperbridge.ui_qt.workers.get_translation_service',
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
        assert overlay.view.status_label.text() == "Cancelled"
        assert overlay.view.status_label.property("status") == "default"  # the user asked for it, not an error
        assert overlay.view.translated_text.toPlainText() == ""

    @pytest.fixture
    def ready_overlay(self, overlay, mocker):
        """Overlay with a configured key; requests are recorded instead of being started."""
        config_service.update_settings({"openai_api_key": "sk-" + "a" * 48})
        overlay.setup_worker = mocker.patch.object(overlay, "_setup_worker", return_value=Mock())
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

        ready_overlay._on_translation_finished("hi there", None)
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

        ready_overlay._on_translation_finished("late result", None)

        assert view.translated_text.toPlainText() == ""
        assert view.status_label.text() == "Cancelled"

    def test_empty_response_is_not_reported_as_completed(self, ready_overlay):
        ready_overlay.view.translate_btn.click()

        ready_overlay._on_translation_finished("  ", None)

        assert ready_overlay.view.status_label.text() == "Model returned empty response"

    def test_known_error_status_from_finished_signal(self, overlay):
        """Known API errors should keep their status from the sole finished signal."""
        overlay._is_api_ready = Mock(return_value=(True, ""))
        overlay._translation_start_time = time.time() - 0.1
        error = APIError(APIErrorType.QUOTA_EXCEEDED, "quota exceeded: billing limit reached")

        overlay._on_translation_finished("", error)

        assert "quota exceeded" in overlay.view.status_label.text().lower()
        assert overlay.findChildren(QMessageBox) == []

    def test_unknown_error_popup_is_shown_once_from_finished_signal(self, overlay):
        """Unknown errors should surface one popup from the sole finished signal."""
        overlay._is_api_ready = Mock(return_value=(True, ""))
        overlay._translation_start_time = time.time() - 0.1
        error_message = "unexpected translator explosion"

        overlay._on_translation_finished("", APIError(APIErrorType.UNKNOWN, error_message))

        assert overlay.view.status_label.text().startswith("Failed (")
        (box,) = overlay.findChildren(QMessageBox)
        assert box.text() == error_message
        assert box.isVisible()
        box.close()

    def test_successful_finished_updates_translation_and_completion_status(self, overlay):
        """Successful completion should populate translated text and show completion timing."""
        overlay._translation_start_time = time.time() - 0.1

        overlay._on_translation_finished("Hola", None)

        assert overlay.view.translated_text.toPlainText() == "Hola"
        assert overlay.view.status_label.text().startswith("Completed in ")
        assert overlay._translation_start_time is None
        assert overlay.findChildren(QMessageBox) == []

    @pytest.mark.parametrize("auto_copy", [True, False])
    def test_successful_finished_uses_current_auto_copy_setting(self, overlay, mocker, auto_copy):
        """Successful results use the current settings object for auto-copy."""
        config_service.update_settings({"auto_copy_translated_overlay": auto_copy})
        copy_text = mocker.patch("whisperbridge.ui_qt.overlay_window.pyperclip.copy")
        overlay._translation_start_time = time.time()

        overlay._on_translation_finished("Hola", None)

        assert copy_text.call_args_list == ([mocker.call("Hola")] if auto_copy else [])

    def test_busy_clipboard_is_reported_and_keeps_the_translation(self, overlay, mocker):
        config_service.update_settings({"auto_copy_translated_overlay": True})
        mocker.patch(
            "whisperbridge.ui_qt.overlay_window.pyperclip.copy", side_effect=pyperclip.PyperclipException("locked")
        )
        overlay._translation_start_time = time.time()

        overlay._on_translation_finished("Hola", None)

        assert overlay.view.translated_text.toPlainText() == "Hola"
        assert overlay.view.status_label.text() == "Clipboard is busy"

    def test_cut_off_answer_is_shown_but_not_copied(self, overlay, mocker):
        config_service.update_settings({"auto_copy_translated_overlay": True})
        copy_text = mocker.patch("whisperbridge.ui_qt.overlay_window.pyperclip.copy")
        overlay._translation_start_time = time.time()

        overlay._on_translation_finished("half", APIError(APIErrorType.CUT_OFF, "details"))

        assert overlay.view.translated_text.toPlainText() == "half"
        assert overlay.view.status_label.text().startswith("Answer cut off (")
        assert overlay.findChildren(QMessageBox) == []
        copy_text.assert_not_called()

    @pytest.mark.parametrize(
        ("error_type", "shown"), [(APIErrorType.CUT_OFF, ""), (APIErrorType.NETWORK, "older translation")]
    )
    def test_answer_without_text_clears_the_older_translation_only_if_cut_off(self, overlay, error_type, shown):
        overlay.view.translated_text.setPlainText("older translation")
        overlay._translation_start_time = time.time()

        overlay._on_translation_finished("", APIError(error_type, "details"))

        assert overlay.view.translated_text.toPlainText() == shown

    # --- Memory Leak Tests ---

    def test_worker_is_deleted_in_the_main_thread(self, qtbot):
        """Deleted in another thread it now and then froze the app: the main one could be creating a widget."""
        from whisperbridge.ui_qt.app import QtApp

        app = QtApp()
        worker = UncancellableWorker()  # this reference stands for the ones a failed request leaves behind
        deleted_in = []
        worker.destroyed.connect(lambda: deleted_in.append(threading.get_ident()), Qt.ConnectionType.DirectConnection)

        app.create_and_run_worker(worker, lambda: None)

        qtbot.waitUntil(lambda: len(deleted_in) == 1 and not app._worker_threads, timeout=3000)
        assert deleted_in == [threading.get_ident()]

    def test_no_worker_leak(self, qtbot, overlay):
        """Verify each manually completed worker is destroyed after cleanup."""
        workers_and_threads = []
        destroyed_spies = []

        for i in range(10):
            worker = overlay._setup_worker(ManualCompletionWorker)
            thread = worker.thread()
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
            worker = overlay._setup_worker(ManualCompletionWorker)
            thread = worker.thread()
            destroyed_spy = QSignalSpy(thread.destroyed)
            threads_and_spies.append((thread, destroyed_spy))
            with qtbot.waitSignal(thread.finished, timeout=1000):
                assert QMetaObject.invokeMethod(worker, "complete_success", Qt.QueuedConnection)
            qtbot.waitUntil(lambda: destroyed_spy.count() == 1, timeout=1000)

        assert all(spy.count() == 1 for _, spy in threads_and_spies)

    # --- Additional Coverage Tests ---

    def test_translation_worker_service_error(self, qtbot, mocker):
        """Test TranslationWorker handles service errors."""
        mock_service = Mock()
        mock_service.translate_text = Mock(side_effect=Exception("Service unavailable"))

        mocker.patch('whisperbridge.ui_qt.workers.get_translation_service', return_value=mock_service)
        worker = TranslationWorker("Hello", "en", "es")
        finished_spy = QSignalSpy(worker.finished)
        worker.run()
        assert finished_spy.count() == 1
        assert finished_spy.at(0) == ["", APIError(APIErrorType.UNKNOWN, "Service unavailable")]

    def test_style_worker_service_error(self, qtbot, mocker):
        """Test StyleWorker handles service errors."""
        mock_service = Mock()
        mock_service.style_text = Mock(side_effect=Exception("Service unavailable"))

        mocker.patch('whisperbridge.ui_qt.workers.get_translation_service', return_value=mock_service)
        worker = StyleWorker("Raw", "Formal")
        finished_spy = QSignalSpy(worker.finished)
        worker.run()
        assert finished_spy.count() == 1
        assert finished_spy.at(0) == ["", APIError(APIErrorType.UNKNOWN, "Service unavailable")]


class TestCaptureOcrTranslateWorker:
    """Tests for CaptureOcrTranslateWorker."""

    @pytest.fixture
    def services(self, mocker):
        """Real settings; stubs for recognition, translation and notifications."""
        config_service.update_settings({"ui_source_language": "auto", "ui_target_language": "ua"})
        translation = Mock(spec=TranslationService)
        translation.translate_text.return_value = TranslationResponse(success=True, translated_text="translated")
        return SimpleNamespace(
            recognize=mocker.patch("whisperbridge.ui_qt.workers.recognize_text", return_value=OCRResult("original")),
            translation=translation,
            get_translation=mocker.patch("whisperbridge.ui_qt.workers.get_translation_service", return_value=translation),
            notifier=mocker.patch("whisperbridge.ui_qt.workers.get_notification_service").return_value,
        )

    @staticmethod
    def _result(worker):
        """Run the worker and return its only result."""
        spy = QSignalSpy(worker.finished)
        worker.run()
        assert spy.count() == 1  # at(0) of an empty spy crashes the whole pytest process
        return spy.at(0)

    def test_text_is_recognized_and_translated(self, services):
        image = object()

        assert self._result(CaptureOcrTranslateWorker(image)) == ["original", "translated", None]
        services.recognize.assert_called_once_with(image)
        services.translation.translate_text.assert_called_once_with("original", ui_source_lang="auto", ui_target_lang="ua")
        services.notifier.info.assert_called_once_with("OCR completed. Translating...")

    def test_recognition_error_is_passed_on_without_a_translation(self, services):
        error = APIError(APIErrorType.UNKNOWN, "vision failed")
        services.recognize.return_value = OCRResult(error=error)

        assert self._result(CaptureOcrTranslateWorker(object())) == ["", "", error]
        services.translation.translate_text.assert_not_called()
        services.notifier.info.assert_not_called()

    def test_failed_translation_keeps_the_recognized_text(self, services):
        error = APIError(APIErrorType.TIMEOUT, "timed out")
        services.translation.translate_text.return_value = TranslationResponse(success=False, error=error)

        assert self._result(CaptureOcrTranslateWorker(object())) == ["original", "", error]

    def test_cut_off_recognition_is_still_named_after_a_good_translation(self, services):
        error = APIError(APIErrorType.CUT_OFF, "details")
        services.recognize.return_value = OCRResult("original", error)

        assert self._result(CaptureOcrTranslateWorker(object())) == ["original", "translated", error]

    def test_cancel_before_the_start_recognizes_nothing(self, services):
        worker = CaptureOcrTranslateWorker(object())
        worker.request_cancel()

        assert self._result(worker) == ["", "", None]
        services.recognize.assert_not_called()

    def test_cancel_during_recognition_discards_the_result(self, services):
        """The user cancels while the OCR request is on its way: nothing may be translated into a window."""
        worker = CaptureOcrTranslateWorker(object())

        def cancel_while_running(_image):
            worker.request_cancel()
            return OCRResult("late text")

        services.recognize.side_effect = cancel_while_running

        assert self._result(worker) == ["", "", None]
        services.translation.translate_text.assert_not_called()

    def test_cancel_during_translation_discards_the_result(self, services):
        worker = CaptureOcrTranslateWorker(object())

        def cancel_while_running(*_args, **_kwargs):
            worker.request_cancel()
            return TranslationResponse(success=True, translated_text="late translation")

        services.translation.translate_text.side_effect = cancel_while_running

        assert self._result(worker) == ["", "", None]

    def test_crash_of_the_recognition_is_reported(self, services):
        services.recognize.side_effect = RuntimeError("processing exploded")

        assert self._result(CaptureOcrTranslateWorker(object())) == [
            "",
            "",
            APIError(APIErrorType.UNKNOWN, "processing exploded"),
        ]

    @pytest.mark.parametrize("crashing", ["translate_text", "get_translation_service"])
    def test_crash_of_the_translation_keeps_the_recognized_text(self, services, crashing):
        failing = services.translation.translate_text if crashing == "translate_text" else services.get_translation
        failing.side_effect = RuntimeError("translation exploded")

        assert self._result(CaptureOcrTranslateWorker(object())) == [
            "original",
            "",
            APIError(APIErrorType.UNKNOWN, "translation exploded"),
        ]


class TestApiTestWorker:
    """Tests for ApiTestWorker."""
    
    def test_api_test_worker_no_models(self, qtbot, mocker):
        """Test API test worker handles no models available."""
        # Patch where the function is imported and used, not where it's defined
        mock_get_api = mocker.patch('whisperbridge.ui_qt.workers.get_api_manager')
        mock_api = Mock()
        mock_api.is_initialized.return_value = True
        mock_api.get_available_models_sync.return_value = []
        mock_get_api.return_value = mock_api
        
        worker = ApiTestWorker("openai", "valid-key", "free")
        finished_spy = QSignalSpy(worker.finished)
        
        worker.run()
        
        assert finished_spy.count() == 1
        assert finished_spy.at(0) == [False, "No models available for this API key"]

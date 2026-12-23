"""OCR from the hotkey to the result window; only the screen and the network are stubs."""

import pytest
from PIL import Image
from PySide6.QtCore import QRect
from PySide6.QtWidgets import QMessageBox

from whisperbridge.core.api_manager.errors import APIError, APIErrorType
from whisperbridge.services import ui_service
from whisperbridge.services.config_service import config_service
from whisperbridge.services.ocr_service import OCRResult
from whisperbridge.services.screen_capture_service import CaptureResult, ScreenCaptureService
from whisperbridge.services.translation_service import TranslationResponse
from whisperbridge.utils.screen_utils import Rectangle

DESKTOP = Rectangle(-200, 0, 400, 200)
SELECTION = QRect(-120, 50, 300, 80)


@pytest.fixture
def capture(ui, mocker):
    """Real capture service with a fake screen: the desktop is red, except the blue selection."""
    mocker.patch.object(ui_service, "BUILD_OCR_ENABLED", True)
    ui.selection_overlay.start = mocker.Mock()
    service = ScreenCaptureService()
    desktop = Image.new("RGB", (DESKTOP.width, DESKTOP.height), "red")
    desktop.paste("blue", (80, 50, 380, 130))
    service.capture_virtual_desktop = mocker.Mock(return_value=CaptureResult(desktop, DESKTOP, True))
    service.capture_area = mocker.Mock(
        side_effect=lambda region: CaptureResult(Image.new("RGB", (region.width, region.height), "green"), region, True)
    )
    mocker.patch.object(ui_service, "get_capture_service", return_value=service)
    return service


def _recognized_image(ui):
    worker, on_finished = ui.app.create_and_run_worker.call_args.args
    assert on_finished is ui.app._handle_worker_finished
    return worker.image


def test_selection_is_cut_out_of_the_frozen_frame(ui, capture):
    ui.activate_ocr()
    frame = capture.capture_virtual_desktop.return_value
    ui.selection_overlay.start.assert_called_once_with(frozen_image=frame.image, frozen_rect=DESKTOP)

    ui.selection_overlay.selectionCompleted.emit(SELECTION)

    image = _recognized_image(ui)
    assert image.size == (300, 80)
    assert image.getcolors() == [(300 * 80, (0, 0, 255))]
    capture.capture_area.assert_not_called()


@pytest.mark.parametrize("reason", ["no frame", "frame too large"])
def test_selection_without_a_frozen_frame_is_captured_from_the_screen(ui, capture, mocker, reason):
    if reason == "no frame":
        capture.capture_virtual_desktop.return_value = CaptureResult(None, None, False, "failed")
    else:
        mocker.patch.object(ui, "MAX_FROZEN_CAPTURE_MEGAPIXELS", 0.01)

    ui.activate_ocr()
    ui.selection_overlay.start.assert_called_once_with()
    ui.selection_overlay.selectionCompleted.emit(SELECTION)

    region = capture.capture_area.call_args.args[0]
    assert (region.x, region.y, region.width, region.height) == (-120, 50, 300, 80)
    assert _recognized_image(ui).getcolors() == [(300 * 80, (0, 128, 0))]


def test_failed_capture_is_reported_and_nothing_is_recognized(ui, capture):
    capture.capture_area.side_effect = lambda region: CaptureResult(None, None, False, "failed")

    ui.selection_overlay.selectionCompleted.emit(SELECTION)

    ui.app.create_and_run_worker.assert_not_called()
    ui.notifier.error.assert_called_once_with("Screen capture failed")


def test_canceled_selection_drops_the_frame(ui, capture):
    ui.activate_ocr()
    ui.selection_overlay.selectionCanceled.emit()

    assert ui._frozen_capture is None
    ui.notifier.info.assert_called_once_with("Canceled")


@pytest.mark.parametrize(
    ("in_build", "in_settings", "message"),
    [(False, True, "OCR is not available in this build."), (True, False, "OCR is disabled in settings.")],
)
def test_switched_off_ocr_says_so_instead_of_starting(ui, capture, mocker, in_build, in_settings, message):
    mocker.patch.object(ui_service, "BUILD_OCR_ENABLED", in_build)
    config_service.update_settings({"ocr_enabled": in_settings})

    ui.activate_ocr()

    ui.selection_overlay.start.assert_not_called()
    ui.notifier.error.assert_called_once_with(message)


def _run_ocr_worker(ui, mocker):
    """Run the OCR worker in its own thread, its result going the way it does in the app."""
    from whisperbridge.ui_qt import workers
    from whisperbridge.ui_qt.app import QtApp

    mocker.patch.object(workers, "recognize_text", return_value=OCRResult("hello"))
    app = QtApp()
    app.services = mocker.Mock(ui_service=ui)
    app.create_and_run_worker(workers.CaptureOcrTranslateWorker(image=object()), app._handle_worker_finished)
    return app


def test_result_of_a_worker_thread_reaches_the_user(ui, qtbot, mocker):
    """The worker emits in its own thread, UIService refuses calls from there: QtApp has to bridge them."""
    from whisperbridge.ui_qt import workers

    translate = mocker.patch.object(workers, "get_translation_service").return_value.translate_text
    translate.return_value = TranslationResponse(success=True, translated_text="привет")

    app = _run_ocr_worker(ui, mocker)

    qtbot.waitUntil(lambda: "ocr" in ui.overlay_windows and ui.overlay_windows["ocr"].isVisible(), timeout=3000)
    assert ui.overlay_windows["ocr"].view.translated_text.toPlainText() == "привет"
    qtbot.waitUntil(lambda: not app._worker_threads, timeout=3000)


def test_crash_in_a_worker_thread_is_named_in_the_window(ui, qtbot, mocker):
    from whisperbridge.ui_qt import workers

    config_service.update_settings({"openai_api_key": "sk-" + "a" * 48})  # without a key the window names that instead
    error = "Error code: 418 - {'error': {'message': 'teapot'}}"  # braces in the text once killed the error handler itself
    mocker.patch.object(workers, "get_translation_service", side_effect=RuntimeError(error))

    app = _run_ocr_worker(ui, mocker)

    qtbot.waitUntil(lambda: "ocr" in ui.overlay_windows and ui.overlay_windows["ocr"].isVisible(), timeout=3000)
    window = ui.overlay_windows["ocr"]
    assert (window.view.original_text.toPlainText(), window.view.translated_text.toPlainText()) == ("hello", "")
    assert window.view.status_label.text() == "Failed"
    (box,) = window.findChildren(QMessageBox)
    assert box.text() == error
    ui.notifier.error.assert_not_called()
    box.close()
    qtbot.waitUntil(lambda: not app._worker_threads, timeout=3000)


def test_selected_area_is_recognized_and_translated_in_the_window(ui, capture, provider, qtbot, mocker):
    """The whole way with real workers and services: only the screen and the network are fake."""
    from whisperbridge.ui_qt.app import QtApp

    ui.app = QtApp()
    ui.app.services = mocker.Mock(ui_service=ui)

    ui.activate_ocr()
    ui.selection_overlay.selectionCompleted.emit(SELECTION)

    qtbot.waitUntil(lambda: "ocr" in ui.overlay_windows and ui.overlay_windows["ocr"].isVisible(), timeout=5000)
    view = ui.overlay_windows["ocr"].view
    assert (view.original_text.toPlainText(), view.translated_text.toPlainText()) == ("giraffe text", "giraffe text")
    assert view.status_label.text() == "Completed"
    recognition, translation = provider.requests
    assert "data:image/jpeg" in recognition.body
    assert "Text to translate:\\ngiraffe text" in translation.body
    qtbot.waitUntil(lambda: not ui.app._worker_threads, timeout=3000)


def test_recognition_error_is_named_in_the_window(ui):
    config_service.update_settings({"openai_api_key": "sk-" + "a" * 48})

    ui.handle_worker_finished("", "", APIError(APIErrorType.RATE_LIMIT, "slow down"))

    assert ui.overlay_windows["ocr"].view.status_label.text() == "Rate limit exceeded"


def test_canceled_recognition_shows_nothing(ui):
    ui.handle_worker_finished("", "", None)

    assert ui.overlay_windows == {}
    ui.notifier.error.assert_not_called()

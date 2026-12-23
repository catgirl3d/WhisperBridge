"""
Qt-based worker classes for background processing in WhisperBridge.
Provides thread-safe workers for OCR/translation and settings saving operations.
"""

from typing import Optional

import shiboken6
from loguru import logger
from PySide6.QtCore import QObject, QThread, Signal, Qt

from ..core import updater
from ..core.api_manager import get_api_manager
from ..core.api_manager.errors import APIErrorType, classify_error
from ..core.provider_catalog import APIProvider
from ..services.config_service import config_service
from ..services.notification_service import get_notification_service
from ..services.ocr_service import recognize_text
from ..services.translation_service import get_translation_service
from ..providers.deepl_adapter import DeepLClientAdapter
from ..core.config import get_deepl_identifier


def start_qt_worker(worker: QObject, on_finished=None):
    """Run `worker` in a thread of its own. When it emits `finished`, the thread ends and both are deleted.

    Returns (worker, thread).
    """
    thread = QThread()
    worker.moveToThread(thread)
    if on_finished is not None:
        worker.finished.connect(on_finished)
    thread.started.connect(worker.run)
    # Stop from the worker thread itself so GUI event-loop load cannot delay
    # the stop; quit() is documented thread-safe.
    worker.finished.connect(thread.quit, Qt.ConnectionType.DirectConnection)

    def _reap_thread():
        # finished is emitted just before the native thread exits; deleting
        # the QThread earlier is undefined behavior, so wait it out first.
        if thread.wait(2000):
            # Neither deleteLater() nor the garbage collector: they may delete the worker in another thread, which
            # freezes the app if this one is creating a widget at that moment
            shiboken6.delete(worker)
            thread.deleteLater()
        else:
            logger.warning("Worker QThread did not fully exit; leaking it")

    thread.finished.connect(_reap_thread, Qt.ConnectionType.QueuedConnection)
    thread.start()
    return worker, thread


class CaptureOcrTranslateWorker(QObject):
    """Recognizes the text in a screenshot and translates it."""

    finished = Signal(str, str, object)  # recognized text, translation, APIError or None; nothing at all if canceled

    def __init__(self, image):
        super().__init__()
        self.image = image
        self._cancel_requested = False

    def request_cancel(self):
        self._cancel_requested = True

    def run(self):
        text = translation = ""
        error = None
        try:
            if not self._cancel_requested:
                result = recognize_text(self.image)
                text, error = result.text, result.error
            if text and not self._cancel_requested:
                get_notification_service().info("OCR completed. Translating...")
                settings = config_service.get_settings()
                response = get_translation_service().translate_text(
                    text, ui_source_lang=settings.ui_source_language, ui_target_lang=settings.ui_target_language
                )
                translation, error = response.translated_text, response.error
        except Exception as e:  # not expected: both services return their errors
            logger.exception("Failed to recognize or translate the selected area")
            error = classify_error(e)

        if self._cancel_requested:
            self.finished.emit("", "", None)
        else:
            self.finished.emit(text, translation, error)


class ApiTestWorker(QObject):
    """Worker for testing API key asynchronously."""

    finished = Signal(bool, str)  # success, error_message

    def __init__(self, provider: str, api_key: str, deepl_plan: str):
        super().__init__()
        self.provider = provider
        self.api_key = api_key
        self.deepl_plan = deepl_plan

    def run(self):
        """Test the API key by sending a request with it."""
        try:
            if self.provider == "deepl":
                # DeepL has no list of models to ask for
                client = DeepLClientAdapter(api_key=self.api_key, timeout=10, plan=self.deepl_plan)
                client.chat.completions.create(
                    model=get_deepl_identifier(), messages=[{"role": "user", "content": "Hello"}], target_lang="DE"
                )
                error = ""
            else:
                api_manager = get_api_manager()
                if not api_manager.is_initialized():
                    api_manager.initialize()
                models, _ = api_manager.get_available_models_sync(
                    provider=APIProvider(self.provider), temp_api_key=self.api_key
                )
                error = "" if models else "No models available for this API key"
        except Exception as e:
            api_error = classify_error(e)
            error = api_error.message
            if api_error.error_type in (APIErrorType.NETWORK, APIErrorType.TIMEOUT):
                error = f"{api_error.error_type.value}: {error}"  # the reason alone is too technical
            logger.exception(f"Test of the {self.provider} key failed: {error}")
        self.finished.emit(not error, error)


class ModelListWorker(QObject):
    """Worker for fetching the available model list asynchronously."""

    finished = Signal(list, str, int)  # models, source, request

    def __init__(self, provider: str, temp_api_key: Optional[str], request: int):
        super().__init__()
        self.provider = provider
        self.temp_api_key = temp_api_key
        self.request = request

    def run(self):
        """Fetch models and emit the result with its request metadata."""
        try:
            api_manager = get_api_manager()
            if not api_manager.is_initialized():
                api_manager.initialize()
            models, source = api_manager.get_available_models_sync(
                provider=APIProvider(self.provider),
                temp_api_key=self.temp_api_key,
            )
            self.finished.emit(list(models), source, self.request)
        except Exception as e:
            logger.exception(f"Failed to fetch models from {self.provider}: {classify_error(e).message}")
            self.finished.emit([], "error", self.request)


class UpdateCheckWorker(QObject):
    """Worker for looking up a newer release on GitHub."""

    finished = Signal(object, str)  # updater.Update or None, error_message

    def run(self):
        try:
            self.finished.emit(updater.find_update(), "")
        except Exception as e:
            logger.warning(f"Update check failed: {e}")
            self.finished.emit(None, str(e) or type(e).__name__)


class UpdateDownloadWorker(QObject):
    """Worker for downloading a new version of the exe."""

    finished = Signal(bool, str)  # success, error_message

    def __init__(self, update: updater.Update):
        super().__init__()
        self.update = update
        self._cancel_requested = False

    def request_cancel(self):
        self._cancel_requested = True

    def run(self):
        try:
            updater.download(self.update, cancelled=lambda: self._cancel_requested)
            self.finished.emit(True, "")
        except Exception as e:
            logger.error(f"Update download failed: {e}")
            self.finished.emit(False, str(e) or type(e).__name__)


def _run_translation_service_request(worker: QObject, call):
    """Emit the result of a translation-service call. It has to be emitted in any case: the thread ends only after that."""
    try:
        response = call(get_translation_service())
        if response.success:
            worker.finished.emit(True, response.translated_text)
        else:
            worker.finished.emit(False, response.error)
    except Exception as e:
        logger.exception(f"{type(worker).__name__} failed: {e}")
        worker.finished.emit(False, classify_error(e))


class TranslationWorker(QObject):
    """Worker for translating text in a background QThread."""

    finished = Signal(bool, object)  # success, text or APIError

    def __init__(self, text_to_translate: str, ui_source_lang: str, ui_target_lang: str):
        super().__init__()
        self.text = text_to_translate
        self.ui_source_lang = ui_source_lang
        self.ui_target_lang = ui_target_lang

    def run(self):
        logger.info("TranslationWorker started")
        _run_translation_service_request(
            self,
            lambda service: service.translate_text(
                self.text,
                ui_source_lang=self.ui_source_lang,
                ui_target_lang=self.ui_target_lang,
            ),
        )


class StyleWorker(QObject):
    """Worker for styling (rewriting) text using presets in a background QThread."""

    finished = Signal(bool, object)  # success, text or APIError

    def __init__(self, text_to_style: str, style_name: str):
        super().__init__()
        self.text = text_to_style
        self.style_name = style_name

    def run(self):
        logger.info(f"StyleWorker started with style: '{self.style_name}'")
        _run_translation_service_request(
            self,
            lambda service: service.style_text(
                self.text,
                style_name=self.style_name,
            ),
        )

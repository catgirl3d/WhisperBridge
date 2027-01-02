"""
Minimal tests for worker classes.
Run with: python -m pytest test_workers.py
"""

import json

import httpx
import pytest
from unittest.mock import Mock

from whisperbridge.ui_qt.workers import ApiTestWorker, ModelListWorker
from whisperbridge.core.api_manager.errors import APIError, APIErrorType
from whisperbridge.core.provider_catalog import APIProvider

class TestWorkers:
    """Test worker signal emissions."""

    def test_model_list_worker_success(self, qapp, mocker):
        """ModelListWorker emits the models and the request number."""
        mock_get_api = mocker.patch("whisperbridge.ui_qt.workers.get_api_manager")
        mock_api = Mock()
        mock_api.get_available_models_sync.return_value = ["gpt-5.4-mini"]
        mock_get_api.return_value = mock_api

        worker = ModelListWorker("openai", "sk-typed", 3)
        results = []
        worker.finished.connect(lambda *args: results.append(list(args)))

        worker.run()

        assert results == [[["gpt-5.4-mini"], "", 3]]
        mock_api.get_available_models_sync.assert_called_once_with(
            provider=APIProvider.OPENAI,
            temp_api_key="sk-typed",
            temp_base_url=None,
        )

    def test_model_list_worker_explains_a_failed_request(self, qapp, mocker):
        """ModelListWorker converts a failed fetch into an empty error result."""
        mock_get_api = mocker.patch("whisperbridge.ui_qt.workers.get_api_manager")
        mock_api = Mock()
        mock_api.get_available_models_sync.side_effect = RuntimeError("API down")
        mock_get_api.return_value = mock_api

        worker = ModelListWorker("google", None, 4)
        results = []
        worker.finished.connect(lambda *args: results.append(list(args)))

        worker.run()

        assert results == [[[], "Failed to retrieve models list", 4]]

    def test_model_list_worker_explains_an_empty_list(self, qapp, mocker):
        """ModelListWorker says that there are no models."""
        mock_get_api = mocker.patch("whisperbridge.ui_qt.workers.get_api_manager")
        mock_api = Mock()
        mock_api.get_available_models_sync.return_value = []
        mock_get_api.return_value = mock_api

        worker = ModelListWorker("openai", None, 5)
        results = []
        worker.finished.connect(lambda *args: results.append(list(args)))

        worker.run()

        assert results == [[[], "No models available", 5]]

    def test_api_test_worker_success(self, qapp, mocker):
        """Test ApiTestWorker emits finished on success."""
        mock_get_api = mocker.patch('whisperbridge.ui_qt.workers.get_api_manager')
        mock_api = Mock()
        mock_api.get_available_models_sync.return_value = ['gpt-5.4-mini']
        mock_get_api.return_value = mock_api

        worker = ApiTestWorker('openai', 'sk-test', 'free')
        results = []
        worker.finished.connect(lambda *args: results.append(list(args)))
        worker.run()

        assert results == [[True, '']]
        mock_api.get_available_models_sync.assert_called_once_with(
            provider=APIProvider.OPENAI, temp_api_key='sk-test'
        )
        mock_api.initialize.assert_not_called()

    def test_custom_model_list_worker_passes_the_base_url(self, qapp, mocker):
        mock_api = mocker.patch("whisperbridge.ui_qt.workers.get_api_manager").return_value
        mock_api.get_available_models_sync.return_value = ["some-model"]

        worker = ModelListWorker("custom", "typed-key", 7, "https://api.example.test/v1")
        results = []
        worker.finished.connect(lambda *args: results.append(list(args)))
        worker.run()

        assert results == [[["some-model"], "", 7]]
        mock_api.get_available_models_sync.assert_called_once_with(
            provider=APIProvider.CUSTOM,
            temp_api_key="typed-key",
            temp_base_url="https://api.example.test/v1",
        )

    def test_custom_api_test_worker_sends_a_request_to_the_typed_address(self, qapp, provider):
        worker = ApiTestWorker("custom", "typed-key", "free", "https://custom.example.test/v1", "my-model")
        results = []
        worker.finished.connect(lambda *args: results.append(list(args)))

        worker.run()

        assert results == [[True, ""]]
        [request] = provider.requests
        assert request.url == "https://custom.example.test/v1/chat/completions"
        assert json.loads(request.body)["model"] == "my-model"

    def test_custom_api_test_worker_reports_a_rejected_key(self, qapp, provider):
        provider.status = 401
        worker = ApiTestWorker("custom", "typed-key", "free", "https://custom.example.test/v1", "my-model")
        results = []
        worker.finished.connect(lambda *args: results.append(list(args)))

        worker.run()

        assert results == [[False, "rejected"]]

    def test_custom_api_test_worker_explains_a_web_page_as_no_answer(self, qapp, provider, monkeypatch):
        # A Base URL that leads to a web page: the library gives the page back as plain text
        monkeypatch.setattr(
            httpx.HTTPTransport,
            "handle_request",
            lambda _transport, request: httpx.Response(
                200, text="<html>Welcome</html>", headers={"content-type": "text/html"}, request=request
            ),
        )
        worker = ApiTestWorker("custom", "typed-key", "free", "https://custom.example.test/v1", "my-model")
        results = []
        worker.finished.connect(lambda *args: results.append(list(args)))

        worker.run()

        assert results == [[False, "No answer from the model. Check the Base URL and the model."]]

    def test_api_test_worker_uses_the_given_deepl_plan(self, qapp, mocker):
        """The plan chosen in the form is tested, not the saved one ('free' by default)."""
        client_class = mocker.patch("whisperbridge.ui_qt.workers.DeepLClientAdapter")

        worker = ApiTestWorker("deepl", "key", "pro")
        results = []
        worker.finished.connect(lambda *args: results.append(list(args)))
        worker.run()

        assert client_class.call_args.kwargs["plan"] == "pro"
        assert results == [[True, ""]]

    def test_translation_worker_success(self, qapp, mocker):
        """Test TranslationWorker translates text and emits finished signal."""
        from whisperbridge.services.translation_service import TranslationResponse
        from whisperbridge.ui_qt.workers import TranslationWorker

        mock_get_service = mocker.patch('whisperbridge.ui_qt.workers.get_translation_service')
        mock_service = Mock()
        mock_service.translate_text.return_value = TranslationResponse(
            "Привет мир",
        )
        mock_get_service.return_value = mock_service

        worker = TranslationWorker("Hello world", "en", "ru")
        results = []
        worker.finished.connect(lambda *args: results.append(list(args)))
        worker.run()

        assert results == [["Привет мир", None]]
        mock_service.translate_text.assert_called_once_with(
            "Hello world",
            ui_source_lang="en",
            ui_target_lang="ru",
        )

    def test_style_worker_success(self, qapp, mocker):
        """Test StyleWorker rewrites text and emits finished signal."""
        from whisperbridge.services.translation_service import TranslationResponse
        from whisperbridge.ui_qt.workers import StyleWorker

        mock_get_service = mocker.patch('whisperbridge.ui_qt.workers.get_translation_service')
        mock_service = Mock()
        mock_service.style_text.return_value = TranslationResponse(
            "Formal Hello",
        )
        mock_get_service.return_value = mock_service

        worker = StyleWorker("Hello", "Formal")
        results = []
        worker.finished.connect(lambda *args: results.append(list(args)))
        worker.run()

        assert results == [["Formal Hello", None]]
        mock_service.style_text.assert_called_once_with(
            "Hello",
            style_name="Formal",
        )

    @pytest.mark.parametrize("worker_name, method", [("TranslationWorker", "translate_text"), ("StyleWorker", "style_text")])
    def test_failed_response_passes_its_message_on(self, qapp, mocker, worker_name, method):
        """The service reports API errors in the response, without raising."""
        from whisperbridge.services.translation_service import TranslationResponse
        from whisperbridge.ui_qt import workers

        service = mocker.patch("whisperbridge.ui_qt.workers.get_translation_service").return_value
        getattr(service, method).return_value = TranslationResponse(
            error=APIError(APIErrorType.QUOTA_EXCEEDED, "quota exceeded")
        )
        args = ("Hello", "en", "ru") if worker_name == "TranslationWorker" else ("Hello", "Formal")
        worker = getattr(workers, worker_name)(*args)
        results = []
        worker.finished.connect(lambda *values: results.append(values))

        worker.run()

        assert results == [("", APIError(APIErrorType.QUOTA_EXCEEDED, "quota exceeded"))]

    @pytest.mark.parametrize("worker_name, args", [("TranslationWorker", ("Hello", "en", "ru")), ("StyleWorker", ("Hello", "Formal"))])
    def test_provider_error_passes_the_service_with_its_type(self, qapp, mocker, worker_name, args):
        """Worker and TranslationService are real, only the API manager fails."""
        from whisperbridge.services import translation_service
        from whisperbridge.ui_qt import workers

        mocker.patch.object(translation_service, "_translation_service", None)
        api_manager = mocker.patch.object(translation_service, "get_api_manager").return_value
        api_manager.make_translation_request.side_effect = httpx.ReadTimeout("The read operation timed out")
        worker = getattr(workers, worker_name)(*args)
        results = []
        worker.finished.connect(lambda *values: results.append(values))

        worker.run()

        assert results == [("", APIError(APIErrorType.TIMEOUT, "The read operation timed out"))]

    def test_update_download_can_be_cancelled(self, mocker):
        """Closing the app must not wait for the rest of the file."""
        from whisperbridge.ui_qt import workers

        download = mocker.patch.object(workers.updater, "download")
        worker = workers.UpdateDownloadWorker(Mock())
        worker.run()
        cancelled = download.call_args.kwargs["cancelled"]

        assert not cancelled()
        worker.request_cancel()
        assert cancelled()


NO_INTERNET = "[Errno 11001] getaddrinfo failed"
OPENAI_KEY = "sk-" + "a" * 48


@pytest.fixture
def no_internet(provider, mocker):
    mocker.patch.object(httpx.HTTPTransport, "handle_request", side_effect=httpx.ConnectError(NO_INTERNET))


def result_of(worker):
    results = []
    worker.finished.connect(lambda *args: results.append(args))
    worker.run()
    [result] = results
    return result


@pytest.mark.parametrize("name, key", [
    ("openai", OPENAI_KEY),
    ("google", "AIza" + "a" * 35),
    ("deepl", "12345678-1234-1234-1234-123456789012:fx"),
])
def test_api_test_says_why_the_key_was_rejected(qapp, provider, name, key):
    provider.status = 403
    provider.error = {"code": 403, "message": "the key was revoked", "status": "PERMISSION_DENIED"}

    assert result_of(ApiTestWorker(name, key, "free")) == (False, "the key was revoked")


def test_api_test_says_that_there_is_no_connection(qapp, no_internet, loguru_caplog):
    assert result_of(ApiTestWorker("openai", OPENAI_KEY, "free")) == (False, f"Network error: {NO_INTERNET}")
    assert f"Test of the openai key failed: Network error: {NO_INTERNET}" in loguru_caplog.text


def test_api_test_says_that_there_was_no_answer(qapp, provider, mocker):
    mocker.patch.object(httpx.HTTPTransport, "handle_request", side_effect=httpx.ReadTimeout("The read operation timed out"))

    result = result_of(ApiTestWorker("openai", OPENAI_KEY, "free"))

    assert result == (False, "Request timed out: The read operation timed out")


def test_api_test_leaves_the_words_of_the_provider_alone(qapp, provider):
    """The provider answered and said why it refused: a name of ours would add nothing."""
    provider.status, provider.error = 429, {"message": "You exceeded your current quota", "code": "insufficient_quota"}

    assert result_of(ApiTestWorker("openai", OPENAI_KEY, "free")) == (False, "You exceeded your current quota")


def test_model_list_logs_why_it_failed(qapp, no_internet, loguru_caplog):
    assert result_of(ModelListWorker("openai", None, 4)) == ([], "Failed to retrieve models list", 4)
    assert f"Failed to fetch models from openai: {NO_INTERNET}" in loguru_caplog.text

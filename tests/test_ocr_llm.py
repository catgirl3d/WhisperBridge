"""
Unit tests for LLM OCR functionality in OCRService.

Tests validate key behaviors without hitting real network.
"""

import base64
from io import BytesIO
from types import SimpleNamespace

import httpx
import openai
import pytest
from unittest.mock import MagicMock
from PIL import Image

from whisperbridge.core.api_manager import APIManager
from whisperbridge.core.api_manager.errors import APIError, APIErrorType
from whisperbridge.core.provider_catalog import APIProvider
from whisperbridge.services.ocr_service import OCRService, OCRRequest, OCRResult
from whisperbridge.services.translation_service import TranslationService
from whisperbridge.ui_qt.workers import CaptureOcrTranslateWorker


class FakeConfigService:
    """Fake config service for testing."""

    def __init__(self):
        self.settings = {}

    def get_setting(self, key):
        return self.settings.get(key)


@pytest.fixture
def fake_config():
    """Create a fake config service."""
    return FakeConfigService()


@pytest.fixture
def openai_api_manager(fake_config):
    """Create a real API manager with only its external client replaced."""
    external_client = MagicMock()
    api_manager = APIManager(fake_config)
    api_manager._is_initialized = True
    api_manager._diag_logged = True
    api_manager._providers._clients[APIProvider.OPENAI] = external_client
    return api_manager, external_client


def test_llm_success_path_preserves_valid_image_payload_and_returns_result(
    fake_config, openai_api_manager, mocker
):
    """The OCR pipeline sends a decodable JPEG payload and returns API text."""
    # Setup
    service = OCRService(fake_config)
    fake_config.settings.update({
        "api_provider": "openai",
        "ocr_llm_prompt": "Extract plain text...",
        "openai_vision_model": "gpt-5.4-mini"
    })

    # Mock only the external provider boundary.
    api_manager, external_client = openai_api_manager
    external_client.chat.completions.create.return_value = SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content="Hello LLM"))],
        usage=None,
    )

    mocker.patch(
        "whisperbridge.services.ocr_service.get_api_manager",
        return_value=api_manager,
    )

    # Action
    tiny_image = Image.new("RGB", (8, 8), color=(20, 40, 60))
    request = OCRRequest(image=tiny_image)
    result = service.process_image(request)

    # Assertions
    assert result.text == "Hello LLM"
    assert result.success is True
    external_client.chat.completions.create.assert_called_once()

    request_kwargs = external_client.chat.completions.create.call_args.kwargs
    assert request_kwargs["model"] == "gpt-5.4-mini"
    assert request_kwargs["max_completion_tokens"] > 0

    messages = request_kwargs["messages"]
    assert messages[0] == {"role": "system", "content": "Extract plain text..."}
    assert messages[1]["role"] == "user"
    assert messages[1]["content"][0] == {
        "type": "text",
        "text": "Extract the text as-is. Keep natural reading order. Return only the text.",
    }

    image_part = messages[1]["content"][1]
    assert image_part["type"] == "image_url"
    data_url = image_part["image_url"]["url"]
    prefix, encoded_image = data_url.split(",", 1)
    assert prefix == "data:image/jpeg;base64"

    decoded_image = base64.b64decode(encoded_image, validate=True)
    with Image.open(BytesIO(decoded_image)) as encoded_pil_image:
        encoded_pil_image.load()
        assert encoded_pil_image.format == "JPEG"
        assert encoded_pil_image.size == tiny_image.size


def test_llm_whitespace_response_is_reported_as_unsuccessful(
    fake_config, openai_api_manager, mocker
):
    """Whitespace-only API text must be reported as an empty OCR result."""
    service = OCRService(fake_config)
    fake_config.settings.update(
        {
            "ocr_llm_prompt": "Extract plain text...",
            "api_provider": "openai",
            "openai_vision_model": "gpt-5.4-mini",
        }
    )
    api_manager, external_client = openai_api_manager
    external_client.chat.completions.create.return_value = SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=" \n\t "))],
        usage=None,
    )
    mocker.patch(
        "whisperbridge.services.ocr_service.get_api_manager",
        return_value=api_manager,
    )

    result = service.process_image(OCRRequest(image=Image.new("RGB", (8, 8))))

    assert result.success is False
    assert result.text == ""
    assert result.confidence == 0.0
    assert result.error == APIError(APIErrorType.UNKNOWN, "No text found in the selected area")


def test_rate_limit_on_every_attempt_is_the_ocr_error(fake_config, openai_api_manager, mocker):
    """The client's rate limit error survives the retries and reaches the OCR result as an APIError."""
    service = OCRService(fake_config)
    fake_config.settings.update(
        {
            "ocr_llm_prompt": "Extract plain text...",
            "api_provider": "openai",
            "openai_vision_model": "gpt-5.4-mini",
        }
    )
    api_manager, external_client = openai_api_manager
    error = openai.RateLimitError(
        "Rate limit reached",
        response=httpx.Response(429, request=httpx.Request("POST", "https://api.example.test/")),
        body=None,
    )
    external_client.chat.completions.create.side_effect = error
    mocker.patch(
        "whisperbridge.services.ocr_service.get_api_manager",
        return_value=api_manager,
    )
    mocker.patch("tenacity.nap.time.sleep")

    result = service.process_image(OCRRequest(image=Image.new("RGB", (8, 8))))

    assert result.success is False
    assert result.error == APIError(APIErrorType.RATE_LIMIT, str(error))
    assert external_client.chat.completions.create.call_count == 3


def test_capture_worker_passes_ui_languages_without_detection_or_swap(qapp, mocker):
    """The worker passes UI language selections to TranslationService."""
    class Settings:
        ui_source_language = "auto"
        ui_target_language = "uk"

        @property
        def auto_swap_en_ru(self):
            raise AssertionError("Worker must not read auto_swap_en_ru")

    ocr_service = mocker.Mock()
    ocr_service.process_image.return_value = OCRResult(
        text="selected text", confidence=0.9, processing_time=0.0, success=True
    )
    translation_service = mocker.Mock(spec=TranslationService, is_available=True)
    translation_service.translate_text.return_value = MagicMock(
        success=True,
        translated_text="translated",
    )
    mocker.patch(
        "whisperbridge.ui_qt.workers.get_ocr_service",
        return_value=ocr_service,
    )
    mocker.patch(
        "whisperbridge.ui_qt.workers.get_translation_service",
        return_value=translation_service,
    )
    mocker.patch(
        "whisperbridge.ui_qt.workers.config_service.get_settings",
        return_value=Settings(),
    )
    mocker.patch(
        "whisperbridge.ui_qt.workers.get_notification_service",
        return_value=mocker.Mock(),
    )

    worker = CaptureOcrTranslateWorker(Image.new("RGB", (8, 8)))
    results = []
    worker.finished.connect(lambda *args: results.append(list(args)))
    worker.run()

    assert results == [["selected text", "translated", "ocr", None]]
    translation_service.detect_language_sync.assert_not_called()
    translation_service.translate_text.assert_called_once_with(
        "selected text",
        ui_source_lang="auto",
        ui_target_lang="uk",
    )


def test_translation_service_owns_detection_and_auto_swap(mocker):
    """TranslationService resolves effective EN/RU direction from raw UI settings."""
    class Settings:
        auto_swap_en_ru = True
        ui_target_language = "uk"

    service = object.__new__(TranslationService)
    service.detect_language_sync = mocker.Mock(return_value="en")
    mocker.patch(
        "whisperbridge.services.translation_service.config_service.get_settings",
        return_value=Settings(),
    )

    source_lang, target_lang = service._determine_languages("selected text", "auto", "uk")

    assert (source_lang, target_lang) == ("en", "ru")
    service.detect_language_sync.assert_called_once_with("selected text")

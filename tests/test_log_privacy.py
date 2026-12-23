"""What the user translates, recognizes and types must not reach the log, whatever its level.

Everything is real except the HTTP transport and the keyboard.
"""

import json
from types import SimpleNamespace

import httpx
import pytest
from loguru import logger
from PIL import Image

from whisperbridge.core import api_manager as api_manager_module
from whisperbridge.services import ocr_service as ocr_module
from whisperbridge.services import translation_service as translation_module
from whisperbridge.services.config_service import config_service
from whisperbridge.services.hotkey_service import HotkeyService
from whisperbridge.services.ocr_service import OCRRequest

SOURCE = "zebra"  # short: logging the beginning of the text is a leak too
ANSWER = "giraffe"


@pytest.fixture
def log():
    """Every message of any level, formatted as in the log file."""
    lines = []
    logger.remove()
    logger.add(lines.append, level=0, format="{level} {name} {message}", diagnose=False)
    yield lines
    logger.remove()


@pytest.fixture
def provider(monkeypatch):
    """Fake network: `answer` is the text in the reply (None: a reply without choices), `status` its HTTP status."""
    fake = SimpleNamespace(answer=f"{ANSWER} text", status=200, requests=[])

    def handle(_transport, request):
        fake.requests.append(request.read().decode())
        if fake.status != 200:
            return httpx.Response(fake.status, json={"error": {"message": "rejected"}}, request=request)
        if "deepl" in request.url.host:
            return httpx.Response(200, json={"translations": [{"text": fake.answer}]}, request=request)
        choices = [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": fake.answer}}]
        body = {"id": "1", "object": "chat.completion", "created": 0, "model": "m", "choices": choices if fake.answer else []}
        return httpx.Response(200, content=json.dumps(body), headers={"content-type": "application/json"}, request=request)

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", handle)
    monkeypatch.setattr(api_manager_module, "_api_manager", None)
    monkeypatch.setattr(translation_module, "_translation_service", None)
    monkeypatch.setattr(ocr_module, "_ocr_service", None)
    config_service.update_settings({
        "api_provider": "openai",
        "openai_api_key": "sk-" + "a" * 48,
        "deepl_api_key": "12345678-1234-1234-1234-123456789012:fx",
    })
    api_manager_module.init_api_manager()
    return fake


def _assert_private(log):
    text = "".join(log).lower()
    for secret in (SOURCE, ANSWER, "data:image", "base64"):
        assert secret not in text


@pytest.mark.parametrize("name", ["openai", "deepl"])
def test_translation_is_not_logged(provider, log, name):
    config_service.update_settings({"api_provider": name})

    response = translation_module.get_translation_service().translate_text(f"{SOURCE} runs", "en", "ru")

    assert response.translated_text == f"{ANSWER} text"
    assert SOURCE in provider.requests[0]
    _assert_private(log)
    assert any(f"{name} answered in" in line for line in log)


def test_restyled_text_is_not_logged(provider, log):
    response = translation_module.get_translation_service().style_text(f"{SOURCE} runs", "Formal")

    assert response.translated_text == f"{ANSWER} text"
    assert SOURCE in provider.requests[0]
    _assert_private(log)
    assert any("openai answered in" in line for line in log)


@pytest.mark.parametrize("answer", [f"{ANSWER} text", None])
def test_recognized_text_and_the_screenshot_are_not_logged(provider, log, answer):
    provider.answer = answer

    result = ocr_module.get_ocr_service().process_image(OCRRequest(image=Image.new("RGB", (8, 8))))

    assert (result.text, result.success) == (answer or "", bool(answer))
    assert "data:image" in provider.requests[0]
    _assert_private(log)
    assert any("openai answered in" in line for line in log)


def test_rejected_request_logs_the_reason_without_the_text(provider, log):
    provider.status = 401
    service = translation_module.get_translation_service()

    assert not service.translate_text(f"{SOURCE} runs", "en", "ru").success
    assert not service.style_text(f"{SOURCE} runs", "Formal").success
    assert not ocr_module.get_ocr_service().process_image(OCRRequest(image=Image.new("RGB", (8, 8)))).success

    _assert_private(log)
    assert any("rejected" in line for line in log)


def test_typed_keys_are_not_logged(log):
    """The hotkey service sees every key pressed in Windows, passwords included."""
    service = HotkeyService()
    log.clear()

    for key in (SimpleNamespace(vk=80), SimpleNamespace(char="p")):
        service._on_press_raw(key)
        service._on_release_raw(key)

    assert log == []

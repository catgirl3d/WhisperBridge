"""What the user translates, recognizes and types must not reach the log, whatever its level.

Everything is real except the HTTP transport and the keyboard.
"""

from types import SimpleNamespace

import pytest
from loguru import logger
from PIL import Image

from whisperbridge.services import translation_service as translation_module
from whisperbridge.services.config_service import config_service
from whisperbridge.services.hotkey_service import HotkeyService
from whisperbridge.services.ocr_service import recognize_text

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


def _assert_private(log):
    text = "".join(log).lower()
    for secret in (SOURCE, ANSWER, "data:image", "base64"):
        assert secret not in text


@pytest.mark.parametrize("name", ["openai", "deepl"])
def test_translation_is_not_logged(provider, log, name):
    config_service.update_settings({"api_provider": name})

    response = translation_module.get_translation_service().translate_text(f"{SOURCE} runs", "en", "ru")

    assert response.translated_text == f"{ANSWER} text"
    assert SOURCE in provider.requests[0].body
    _assert_private(log)
    assert any(f"{name} answered in" in line for line in log)


def test_restyled_text_is_not_logged(provider, log):
    response = translation_module.get_translation_service().style_text(f"{SOURCE} runs", "Formal")

    assert response.translated_text == f"{ANSWER} text"
    assert SOURCE in provider.requests[0].body
    _assert_private(log)
    assert any("openai answered in" in line for line in log)


@pytest.mark.parametrize("answer", [f"{ANSWER} text", None])
def test_recognized_text_and_the_screenshot_are_not_logged(provider, log, answer):
    provider.answer, provider.has_choices = answer, answer is not None

    result = recognize_text(Image.new("RGB", (8, 8)))

    assert (result.text, result.error is None) == (answer or "", bool(answer))
    assert "data:image" in provider.requests[0].body
    _assert_private(log)
    assert any("openai answered in" in line for line in log)


def test_rejected_request_logs_the_reason_without_the_text(provider, log):
    provider.status = 401
    service = translation_module.get_translation_service()

    assert not service.translate_text(f"{SOURCE} runs", "en", "ru").success
    assert not service.style_text(f"{SOURCE} runs", "Formal").success
    assert recognize_text(Image.new("RGB", (8, 8))).error

    _assert_private(log)
    for failure in ("Translation failed", "Styling failed", "Text recognition failed"):
        assert any(failure in line and "rejected" in line for line in log)


def test_cut_off_answer_is_not_logged(provider, log):
    provider.finish_reason = "length"
    service = translation_module.get_translation_service()

    assert service.translate_text(f"{SOURCE} runs", "en", "ru").translated_text == f"{ANSWER} text"
    assert service.style_text(f"{SOURCE} runs", "Formal").translated_text == f"{ANSWER} text"
    assert recognize_text(Image.new("RGB", (8, 8))).text == f"{ANSWER} text"

    _assert_private(log)
    for failure in ("Translation failed", "Styling failed", "Text recognition failed"):
        assert any(failure in line and "length" in line for line in log)


def test_typed_keys_are_not_logged(log):
    """The hotkey service sees every key pressed in Windows, passwords included."""
    service = HotkeyService()
    log.clear()

    for key in (SimpleNamespace(vk=80), SimpleNamespace(char="p")):
        service._on_press_raw(key)
        service._on_release_raw(key)

    assert log == []

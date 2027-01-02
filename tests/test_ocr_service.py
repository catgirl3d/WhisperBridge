"""Text recognition: what is sent to the provider and what comes back.

Everything is real except the HTTP transport.
"""

import base64
import json
from io import BytesIO

import pytest
from PIL import Image

from whisperbridge.core.api_manager.errors import APIError, APIErrorType
from whisperbridge.services.config_service import config_service
from whisperbridge.services.ocr_service import recognize_text

INSTRUCTION = "Extract the text as-is. Keep natural reading order. Return only the text."
NO_TEXT = APIError(APIErrorType.UNKNOWN, "No text found in the selected area")
COLOUR = (200, 100, 50)


def recognize(image):
    result = recognize_text(image)
    return result.text, result.error


def screenshot(size=(64, 32), mode="RGB"):
    return Image.new(mode, size, COLOUR)


def sent_body(provider):
    assert len(provider.requests) == 1
    return json.loads(provider.requests[0].body)


def sent_image(part):
    assert part["type"] == "image_url"
    prefix, data = part["image_url"]["url"].split(",", 1)
    assert prefix == "data:image/jpeg;base64"
    image = Image.open(BytesIO(base64.b64decode(data, validate=True)))
    assert image.format == "JPEG"
    return image


def test_request_has_the_prompt_the_model_and_the_screenshot(provider):
    config_service.update_settings({"ocr_llm_prompt": "Read the picture.", "openai_vision_model": "gpt-own-vision"})

    assert recognize(screenshot()) == ("giraffe text", None)

    body = sent_body(provider)
    image = sent_image(body["messages"][1]["content"].pop())
    assert body["messages"] == [
        {"role": "system", "content": "Read the picture."},
        {"role": "user", "content": [{"type": "text", "text": INSTRUCTION}]},
    ]
    assert body["model"] == "gpt-own-vision"
    assert image.size == (64, 32)
    for channel, (darkest, lightest) in zip(COLOUR, image.convert("RGB").getextrema()):
        assert channel - 5 <= darkest <= lightest <= channel + 5


def test_large_screenshot_is_scaled_down(provider):
    recognize(screenshot((2560, 640)))

    assert sent_image(sent_body(provider)["messages"][1]["content"][1]).size == (1280, 320)


def test_transparent_screenshot_is_accepted(provider):
    assert recognize(screenshot(mode="RGBA")) == ("giraffe text", None)
    assert len(provider.requests) == 1


def test_without_a_prompt_the_instruction_is_the_system_message(provider):
    config_service.update_settings({"ocr_llm_prompt": ""})

    recognize(screenshot())

    assert sent_body(provider)["messages"][0] == {"role": "system", "content": INSTRUCTION}


def test_google_gets_the_vision_model_from_the_settings(provider):
    config_service.update_settings({
        "api_provider": "google", "google_api_key": "AIza" + "x" * 35, "google_vision_model": "gemini-own-vision",
    })

    assert recognize(screenshot()) == ("giraffe text", None)
    assert "/models/gemini-own-vision:generateContent" in provider.requests[0].url


def test_custom_provider_gets_the_vision_model_from_the_settings(provider):
    config_service.update_settings({
        "api_provider": "custom", "custom_api_key": "any-key",
        "custom_base_url": "https://custom.example.test/v1", "custom_model": "my-model",
        "custom_vision_model": "custom-own-vision",
    })

    assert recognize(screenshot()) == ("giraffe text", None)
    assert provider.requests[0].url == "https://custom.example.test/v1/chat/completions"
    assert sent_body(provider)["model"] == "custom-own-vision"


def test_custom_provider_without_a_vision_model_is_an_error_without_a_request(provider):
    config_service.update_settings({
        "api_provider": "custom", "custom_api_key": "any-key",
        "custom_base_url": "https://custom.example.test/v1", "custom_model": "my-model", "custom_vision_model": "",
    })

    text, error = recognize(screenshot())

    assert (text, error.message) == ("", "No vision model is selected. Choose one in the settings.")
    assert provider.requests == []


@pytest.mark.parametrize("name", ["openai", "google"])
def test_length_of_the_answer_is_left_to_the_model(provider, name):
    """A limit counts the reasoning too: with ours, answers of new models came back cut."""
    config_service.update_settings({"api_provider": name, "google_api_key": "AQ." + "a" * 50})

    assert recognize(screenshot()) == ("giraffe text", None)

    assert '"max' not in provider.requests[0].body


@pytest.mark.parametrize("name, sent", [("openai", None), ("google", "LOW")])
def test_chosen_reasoning_effort_is_only_for_text(provider, name, sent):
    config_service.update_settings({
        "api_provider": name, "google_api_key": "AQ." + "a" * 50, "google_vision_model": "gemini-4-neon",
        "openai_reasoning_effort": "high", "google_reasoning_effort": "high",
    })

    assert recognize(screenshot()) == ("giraffe text", None)

    body = sent_body(provider)
    thinking = body.get("generationConfig", {}).get("thinkingConfig", {})
    assert (body.get("reasoning_effort") or thinking.get("thinking_level")) == sent


@pytest.mark.parametrize("answer, expected", [
    ("  two\nlines \n", "two\nlines"),
    ('"quoted"', '"quoted"'),
])
def test_recognized_text_is_only_trimmed(provider, answer, expected):
    provider.answer = answer

    assert recognize(screenshot()) == (expected, None)


@pytest.mark.parametrize("answer, has_choices", [(None, True), ("", True), (" \n ", True), ("unused", False)])
def test_answer_without_text_is_an_error(provider, answer, has_choices):
    provider.answer, provider.has_choices = answer, has_choices

    assert recognize(screenshot()) == ("", NO_TEXT)


def test_cut_off_answer_has_the_text_and_the_error(provider):
    provider.finish_reason = "length"

    text, error = recognize(screenshot())

    assert (text, error.error_type) == ("giraffe text", APIErrorType.CUT_OFF)
    assert len(provider.requests) == 1


@pytest.mark.parametrize("status, error_type, attempts", [
    (401, APIErrorType.UNKNOWN, 1),
    (429, APIErrorType.RATE_LIMIT, 3),
    (500, APIErrorType.SERVER_ERROR, 3),
])
def test_provider_error_is_reported(provider, mocker, status, error_type, attempts):
    mocker.patch("tenacity.nap.time.sleep")
    provider.status = status

    text, error = recognize(screenshot())

    assert (text, error.error_type) == ("", error_type)
    assert len(provider.requests) == attempts


def test_missing_vision_model_is_an_error_without_a_request(provider):
    config_service.update_settings({"openai_vision_model": ""})

    text, error = recognize(screenshot())

    assert (text, error.message) == ("", "No vision model is selected. Choose one in the settings.")
    assert provider.requests == []


def test_without_any_client_the_recognition_fails(provider):
    config_service.update_settings({"openai_api_key": None, "google_api_key": None, "deepl_api_key": None})

    text, error = recognize(screenshot())

    assert text == ""
    assert "is not available" in error.message
    assert provider.requests == []


def test_deepl_cannot_read_images(provider):
    config_service.update_settings({"api_provider": "deepl"})

    text, error = recognize(screenshot())

    assert (text, error.message) == (
        "", "DeepL cannot read text in images. Choose another provider in the settings."
    )
    assert provider.requests == []

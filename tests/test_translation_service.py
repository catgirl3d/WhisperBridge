"""Translation and restyling through the public methods: what is sent to the provider and what comes back.

Everything is real except the HTTP transport.
"""

import json
from urllib.parse import parse_qs

import httpx
import pytest

from whisperbridge.core.api_manager import get_api_manager
from whisperbridge.core.api_manager.errors import APIError, APIErrorType
from whisperbridge.services.config_service import config_service
from whisperbridge.services.translation_service import get_translation_service

ENGLISH = "the cat is on the table"
RUSSIAN = "это был хороший день, но мы устали"
UKRAINIAN = "дякую, це дуже гарно"

STYLES = [{"name": "Plain", "prompt": "Make it plain."}, {"name": "Formal", "prompt": "Make it formal."}]
LANGUAGE_POLICY = (
    "Important language policy:\n"
    "- Detect the input language and return the rewritten text in the same language.\n"
    "- Do not translate into another language.\n"
    "- Output only the rewritten text without explanations."
)


def translate(text, source="auto", target="de"):
    return get_translation_service().translate_text(text, ui_source_lang=source, ui_target_lang=target)


def style(text, style_name="Formal"):
    return get_translation_service().style_text(text, style_name=style_name)


def sent_messages(provider):
    assert len(provider.requests) == 1
    return json.loads(provider.requests[0].body)["messages"]


def from_to(source, target, text):
    return (
        f"Translate the following text from {source} to {target}.\n"
        f"Return only the translated text.\n\nText to translate:\n{text}\n"
    )


@pytest.mark.parametrize("auto_swap, text, source, target, expected", [
    (True, ENGLISH, "auto", "de", ("en", "ru")),
    (True, RUSSIAN, "en", "de", ("ru", "en")),
    (True, UKRAINIAN, "auto", "de", ("ua", "de")),
    (False, ENGLISH, "auto", "de", ("en", "de")),
    (False, RUSSIAN, "en", "de", ("en", "de")),
])
def test_languages_of_the_request(provider, auto_swap, text, source, target, expected):
    config_service.update_settings({"auto_swap_en_ru": auto_swap, "system_prompt": "Be a translator."})

    assert translate(text, source, target).error is None

    assert sent_messages(provider) == [
        {"role": "system", "content": "Be a translator."},
        {"role": "user", "content": from_to(*expected, text)},
    ]


def test_text_without_letters_is_translated_from_an_unnamed_language(provider):
    config_service.update_settings({"system_prompt": "Be a translator."})

    assert translate("12345 !!").error is None

    assert sent_messages(provider) == [
        {"role": "system", "content": "Be a translator."},
        {"role": "user", "content": (
            "Translate the following text to de.\n"
            "If the source language is already de, return the original text unchanged.\n"
            "Return only the translated text.\n"
            "\n"
            "Text to translate:\n"
            "12345 !!\n"
        )},
    ]


def test_openai_gets_the_model_from_the_settings(provider):
    config_service.update_settings({"openai_model": "gpt-own-model"})

    translate(ENGLISH)

    assert json.loads(provider.requests[0].body)["model"] == "gpt-own-model"


def test_google_gets_the_model_from_the_settings(provider):
    config_service.update_settings({
        "api_provider": "google", "google_api_key": "AIza" + "x" * 35, "google_model": "gemini-own-model",
    })
    get_api_manager().reinitialize()

    response = translate(ENGLISH)

    assert (response.translated_text, response.error) == ("giraffe text", None)
    assert "/models/gemini-own-model:generateContent" in provider.requests[0].url


@pytest.mark.parametrize("name", ["openai", "google"])
def test_length_of_the_answer_is_left_to_the_model(provider, name):
    """A limit counts the reasoning too: with ours, answers of new models came back cut."""
    config_service.update_settings({"api_provider": name, "google_api_key": "AQ." + "a" * 50})
    get_api_manager().reinitialize()

    assert translate(ENGLISH).error is None

    assert '"max' not in provider.requests[0].body


@pytest.mark.parametrize("name, chosen, sent", [
    ("openai", "not_set", None),
    ("openai", "none", "none"),
    ("openai", "high", "high"),
    ("google", "not_set", None),
    ("google", "minimal", "MINIMAL"),
    ("google", "low", "LOW"),
    ("google", "high", "HIGH"),
])
def test_chosen_reasoning_effort_is_sent(provider, name, chosen, sent):
    other = {"openai": "google", "google": "openai"}[name]
    config_service.update_settings({
        "api_provider": name, "google_api_key": "AQ." + "a" * 50, "google_model": "gemini-4-neon",
        f"{name}_reasoning_effort": chosen, f"{other}_reasoning_effort": "medium",
    })
    get_api_manager().reinitialize()

    assert translate(ENGLISH).error is None

    body = json.loads(provider.requests[0].body)
    thinking = body.get("generationConfig", {}).get("thinkingConfig", {})
    assert (body.get("reasoning_effort") or thinking.get("thinking_level")) == sent


@pytest.mark.parametrize("text, source, target, form", [
    (ENGLISH, "auto", "de", {"text": [ENGLISH], "source_lang": ["EN"], "target_lang": ["DE"]}),
    (UKRAINIAN, "auto", "en", {"text": [UKRAINIAN], "source_lang": ["UK"], "target_lang": ["EN"]}),
    ("12345 !!", "auto", "de", {"text": ["12345 !!"], "target_lang": ["DE"]}),
])
def test_deepl_gets_the_bare_text_and_the_languages(provider, text, source, target, form):
    config_service.update_settings({"api_provider": "deepl", "auto_swap_en_ru": False})

    assert translate(text, source, target).error is None

    assert len(provider.requests) == 1
    assert parse_qs(provider.requests[0].body) == form


@pytest.mark.parametrize("name", ["openai", "deepl"])
@pytest.mark.parametrize("answer, expected", [
    ("  padded \n", "padded"),
    ('"quoted"', '"quoted"'),
    ("Translation: x", "Translation: x"),
])
def test_answer_is_only_trimmed(provider, name, answer, expected):
    """Quotes and words around the text may belong to it."""
    config_service.update_settings({"api_provider": name})
    provider.answer = answer

    response = translate(ENGLISH)

    assert (response.translated_text, response.error) == (expected, None)


def test_missing_answer_is_an_empty_text(provider):
    provider.answer = None

    response = translate(ENGLISH)

    assert (response.translated_text, response.error) == ("", None)


@pytest.mark.parametrize("style_name, style_prompt", [(" formal ", "Make it formal."), ("Gone", "Make it plain.")])
def test_style_request(provider, style_name, style_prompt):
    config_service.update_settings({"text_styles": STYLES})

    assert style(ENGLISH, style_name).error is None

    assert sent_messages(provider) == [
        {"role": "system", "content": f"{style_prompt}\n\n{LANGUAGE_POLICY}\n- Input language code: en. Respond in en."},
        {"role": "user", "content": f"Text to rewrite:\n{ENGLISH}\n"},
    ]


def test_style_request_for_text_without_letters_names_no_language(provider):
    config_service.update_settings({"text_styles": STYLES})

    assert style("12345 !!").error is None

    assert sent_messages(provider) == [
        {"role": "system", "content": f"Make it formal.\n\n{LANGUAGE_POLICY}"},
        {"role": "user", "content": "Text to rewrite:\n12345 !!\n"},
    ]


def test_restyled_answer_is_only_trimmed(provider):
    provider.answer = ' "Good day." \n'

    response = style(ENGLISH)

    assert (response.translated_text, response.error) == ('"Good day."', None)


@pytest.mark.parametrize("styles, message", [
    ([], "No style presets configured. Please add styles in settings."),
    ([{"name": "Formal", "prompt": "  "}], "Selected style 'Formal' has empty prompt"),
])
def test_unusable_style_is_an_error_without_a_request(provider, styles, message):
    config_service.update_settings({"text_styles": styles})

    response = style(ENGLISH)

    assert response.translated_text == ""
    assert response.error.message == message
    assert provider.requests == []


@pytest.mark.parametrize("request_text", [translate, style])
def test_missing_model_is_an_error_without_a_request(provider, request_text):
    config_service.update_settings({"openai_model": ""})

    response = request_text(ENGLISH)

    assert response.error.message == "No translation model is selected. Choose one in the settings."
    assert provider.requests == []


@pytest.mark.parametrize("request_text", [translate, style])
@pytest.mark.parametrize("status, error_type", [
    (401, APIErrorType.UNKNOWN),
    (429, APIErrorType.RATE_LIMIT),
    (500, APIErrorType.SERVER_ERROR),
])
def test_provider_error_is_reported_in_the_response(provider, mocker, request_text, status, error_type):
    mocker.patch("tenacity.nap.time.sleep")
    provider.status = status

    response = request_text(ENGLISH)

    assert response.translated_text == ""
    assert response.error.error_type == error_type


@pytest.mark.parametrize("name, status, error, error_type, attempts", [
    ("openai", 400, {"message": "network connection timeout, billing quota, rate limit"}, APIErrorType.UNKNOWN, 1),
    ("openai", 401, {"message": "Incorrect API key provided"}, APIErrorType.UNKNOWN, 1),
    ("openai", 429, {"message": "Add a payment method in billing", "code": "rate_limit_exceeded"}, APIErrorType.RATE_LIMIT, 3),
    ("openai", 429, {"message": "Too fast", "type": "rate_limit_error", "code": "slow_down"}, APIErrorType.RATE_LIMIT, 3),
    ("openai", 429, {"message": "No money", "code": "credit_balance_exhausted"}, APIErrorType.QUOTA_EXCEEDED, 1),
    ("openai", 503, {"message": "Overloaded"}, APIErrorType.SERVER_ERROR, 3),
    ("openai", 504, {"message": "Too slow"}, APIErrorType.TIMEOUT, 1),
    ("google", 400, {"message": "API key not valid"}, APIErrorType.UNKNOWN, 1),
    ("google", 402, {"message": "No money"}, APIErrorType.QUOTA_EXCEEDED, 1),
    ("google", 429, {"message": "You exceeded your current quota"}, APIErrorType.RATE_LIMIT, 3),
    ("google", 503, {"message": "Overloaded"}, APIErrorType.SERVER_ERROR, 3),
    ("google", 504, {"message": "Too slow"}, APIErrorType.TIMEOUT, 1),
    ("deepl", 403, {}, APIErrorType.UNKNOWN, 1),
    ("deepl", 408, {}, APIErrorType.TIMEOUT, 1),
    ("deepl", 429, {}, APIErrorType.RATE_LIMIT, 3),
    ("deepl", 456, {}, APIErrorType.QUOTA_EXCEEDED, 1),
    ("deepl", 503, {}, APIErrorType.SERVER_ERROR, 3),
])
def test_error_is_recognized_by_its_status_and_code(provider, mocker, name, status, error, error_type, attempts):
    """The errors are made by the real libraries. The words in them mean nothing."""
    mocker.patch("time.sleep")
    config_service.update_settings({"api_provider": name, "google_api_key": "AIza" + "a" * 35 if name == "google" else None})
    get_api_manager().reinitialize()
    provider.status, provider.error = status, error

    response = translate(ENGLISH)

    assert response.error.error_type == error_type
    assert len(provider.requests) == attempts


@pytest.mark.parametrize("name", ["openai", "google", "deepl"])
@pytest.mark.parametrize("reply, message", [
    ({"json": {"error": {"message": "No such model"}}}, "No such model"),
    ({"text": "<html><body>Blocked</body></html>"}, "HTTP 403 Forbidden"),
])
def test_error_of_the_real_library_is_readable(provider, mocker, name, reply, message):
    config_service.update_settings({"api_provider": name, "google_api_key": "AIza" + "a" * 35 if name == "google" else None})
    get_api_manager().reinitialize()
    mocker.patch.object(
        httpx.HTTPTransport, "handle_request", autospec=True,
        side_effect=lambda _transport, request: httpx.Response(403, request=request, **reply),
    )

    assert translate(ENGLISH).error == APIError(APIErrorType.UNKNOWN, message)


@pytest.mark.parametrize("name", ["google", "deepl"])
def test_request_is_repeated_after_a_dropped_connection(provider, mocker, name):
    config_service.update_settings({"api_provider": name, "google_api_key": "AIza" + "a" * 35})
    get_api_manager().reinitialize()
    answer = httpx.HTTPTransport.handle_request
    errors = [httpx.RemoteProtocolError("Server disconnected without sending a response.")]

    def drop_the_first(transport, request):
        if errors:
            raise errors.pop()
        return answer(transport, request)

    mocker.patch.object(httpx.HTTPTransport, "handle_request", drop_the_first)
    sleep = mocker.patch("time.sleep")

    response = translate("zebra")

    assert (response.translated_text, response.error) == ("giraffe text", None)
    assert [pause.args[0] for pause in sleep.call_args_list] == [1]


@pytest.mark.parametrize("name", ["openai", "google", "deepl"])
def test_log_names_the_reason_of_a_failed_connection(provider, mocker, loguru_caplog, name):
    """The error of the OpenAI library itself says only "Connection error."."""
    config_service.update_settings({"api_provider": name, "google_api_key": "AIza" + "a" * 35 if name == "google" else None})
    get_api_manager().reinitialize()
    reason = "[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed"
    mocker.patch.object(httpx.HTTPTransport, "handle_request", side_effect=httpx.ConnectError(reason))
    mocker.patch("time.sleep")

    assert translate(ENGLISH).error == APIError(APIErrorType.NETWORK, reason)
    assert f"API request failed: Network error - {reason}" in [record.message for record in loguru_caplog.records]


@pytest.mark.parametrize("request_text", [translate, style])
def test_without_any_client_the_request_fails(provider, request_text):
    config_service.update_settings({"openai_api_key": None, "google_api_key": None, "deepl_api_key": None})
    get_api_manager().reinitialize()

    response = request_text(ENGLISH)

    assert "is not available" in response.error.message
    assert provider.requests == []


def use_google():
    config_service.update_settings({
        "api_provider": "google", "google_api_key": "AIza" + "x" * 35, "google_model": "gemini-own-model",
    })
    get_api_manager().reinitialize()


@pytest.mark.parametrize("name", ["openai", "google"])
def test_answer_without_choices_is_an_empty_text(provider, name):
    if name == "google":
        use_google()
    provider.has_choices = False

    response = translate(ENGLISH)

    assert (response.translated_text, response.error) == ("", None)


@pytest.mark.parametrize("request_text", [translate, style])
@pytest.mark.parametrize("name, reason", [("openai", "length"), ("google", "MAX_TOKENS")])
def test_cut_off_answer_has_the_text_and_the_error(provider, request_text, name, reason):
    if name == "google":
        use_google()
    provider.finish_reason = reason

    response = request_text(ENGLISH)

    assert response.translated_text == "giraffe text"
    assert response.error.error_type == APIErrorType.CUT_OFF
    assert len(provider.requests) == 1


def test_filtered_answer_is_explained(provider):
    provider.finish_reason = "content_filter"

    response = translate(ENGLISH)

    assert response.translated_text == "giraffe text"
    assert response.error.error_type == APIErrorType.UNKNOWN
    assert "content_filter" in response.error.message
    assert len(provider.requests) == 1

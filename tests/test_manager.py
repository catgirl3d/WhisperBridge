"""
Tests for APIManager class in api_manager.manager module.

This module tests API manager integration functionality including:
- Preparing and resetting the clients
- Request handling with retry logic
- Translation requests
- Vision requests
- Response text extraction
"""

import httpx
import openai
import pytest
from openai.types.chat import ChatCompletion

from whisperbridge.core.api_manager import get_api_manager
from whisperbridge.core.api_manager.errors import IncompleteAnswer
from whisperbridge.core.api_manager.manager import APIManager
from whisperbridge.core.provider_catalog import APIProvider
from whisperbridge.services.config_service import config_service

REQUEST = httpx.Request("POST", "https://api.example.test/")
RATE_LIMIT_ERROR = openai.RateLimitError("slow down", response=httpx.Response(429, request=REQUEST), body=None)
AUTHENTICATION_ERROR = openai.AuthenticationError("bad key", response=httpx.Response(401, request=REQUEST), body=None)


# ============================================================================
# API Manager Fixtures with a provider (Specific to this file)
# ============================================================================

@pytest.fixture
def openai_manager(api_manager, config_openai, mock_openai_client):
    """API manager with OpenAI selected."""
    return api_manager


@pytest.fixture
def google_manager(api_manager, config_google, mock_google_client):
    """API manager with Google selected."""
    return api_manager


@pytest.fixture
def deepl_manager(api_manager, config_deepl, mock_deepl_client):
    """API manager with DeepL selected."""
    return api_manager


KEYS = {
    "openai_api_key": "sk-" + "a" * 48,
    "google_api_key": "AIza" + "a" * 35,
    "deepl_api_key": "12345678-1234-1234-1234-123456789012:fx",
}


class TestPrepareAndReset:
    """The clients and model lists follow the settings."""

    def test_reset_forgets_the_model_list_and_takes_the_new_key(self, mocker):
        def client_of(api_key, **kwargs):
            client = mocker.Mock()
            client.models.list.return_value.data = [mocker.Mock(id="gpt-5.4-mini" if api_key.endswith("a") else "gpt-5.7")]
            return client

        mocker.patch("whisperbridge.core.api_manager.providers.openai.OpenAI", side_effect=client_of)
        config_service.update_settings({"openai_api_key": "sk-" + "a" * 48})
        manager = APIManager(config_service)
        assert manager.get_available_models_sync(APIProvider.OPENAI) == ["gpt-5.4-mini"]

        config_service.update_settings({"openai_api_key": "sk-" + "b" * 48})
        manager.reset()

        assert manager.get_available_models_sync(APIProvider.OPENAI) == ["gpt-5.7"]

    def test_prepare_client_creates_only_the_client_of_the_selected_provider(self, mocker):
        create_client = mocker.patch("whisperbridge.core.api_manager.providers.create_client")
        config_service.update_settings({**KEYS, "api_provider": "google"})

        APIManager(config_service).prepare_client()

        assert [call.args[0] for call in create_client.call_args_list] == [APIProvider.GOOGLE]

    def test_prepare_client_without_a_key_does_not_raise(self, mocker):
        create_client = mocker.patch("whisperbridge.core.api_manager.providers.create_client")

        APIManager(config_service).prepare_client()

        create_client.assert_not_called()

    def test_prepare_client_does_not_raise_if_the_client_cannot_be_created(self, mocker):
        create_client = mocker.patch(
            "whisperbridge.core.api_manager.providers.create_client", side_effect=RuntimeError("no certificates")
        )
        config_service.update_settings(KEYS)

        APIManager(config_service).prepare_client()

        create_client.assert_called_once()

    def test_key_of_another_provider_is_not_used(self, provider):
        config_service.update_settings({"api_provider": "google"})

        with pytest.raises(RuntimeError, match="not available"):
            get_api_manager().make_translation_request(
                messages=[{"role": "user", "content": "Hello"}], model_hint="gemini-2.5-flash"
            )

        assert provider.requests == []


class TestMakeRequestSync:
    """Tests for make_request_sync method."""

    def test_make_request_sync_success(self, openai_manager):
        """Test successful API request."""
        # Act
        result = openai_manager.make_request_sync(
            APIProvider.OPENAI,
            model="gpt-5.4-mini",
            messages=[{"role": "user", "content": "Hello"}],
        )

        # Assert
        assert result is not None

    def test_make_request_sync_retry_on_rate_limit(self, api_manager, mock_config_service, mocker):
        """Test retry logic on rate limit error."""
        # Arrange
        mock_config_service.get_setting.side_effect = lambda key: {
            "openai_api_key": "sk-test123",
            "api_provider": "openai",
            "api_timeout": 30,
        }.get(key)

        # First two calls fail, third succeeds
        mock_response = mocker.Mock()
        mock_response.choices = [mocker.Mock()]
        mock_response.choices[0].message.content = "Test response"
        mock_client = mocker.Mock()
        mock_client.chat.completions.create.side_effect = [RATE_LIMIT_ERROR, RATE_LIMIT_ERROR, mock_response]

        mocker.patch(
            "whisperbridge.core.api_manager.providers.openai.OpenAI",
            return_value=mock_client
        )

        # Act
        # Note: tenancy retry will wait, so this test might take a few seconds
        # BUT we can mock the wait to make it fast
        mocker.patch("tenacity.nap.time.sleep")
        
        result = api_manager.make_request_sync(
            APIProvider.OPENAI,
            model="gpt-5.4-mini",
            messages=[{"role": "user", "content": "Hello"}],
        )

        # Assert
        assert result is not None
        assert mock_client.chat.completions.create.call_count == 3

    def test_make_request_sync_raises_rate_limit_error_after_three_attempts(self, api_manager, mock_config_service, mocker):
        """A rate limit that lasts through every attempt is raised as it was, not wrapped in a retry error."""
        mock_config_service.get_setting.side_effect = lambda key: {
            "openai_api_key": "sk-test123",
            "api_provider": "openai",
            "api_timeout": 30,
        }.get(key)

        mock_client = mocker.Mock()
        mock_client.chat.completions.create.side_effect = RATE_LIMIT_ERROR

        mocker.patch(
            "whisperbridge.core.api_manager.providers.openai.OpenAI",
            return_value=mock_client
        )

        mocker.patch("tenacity.nap.time.sleep")

        with pytest.raises(openai.RateLimitError) as caught:
            api_manager.make_request_sync(
                APIProvider.OPENAI,
                model="gpt-5.4-mini",
                messages=[{"role": "user", "content": "Hello"}],
            )

        assert caught.value is RATE_LIMIT_ERROR
        assert mock_client.chat.completions.create.call_count == 3

    def test_make_request_sync_no_retry_on_auth_error(self, api_manager, mock_config_service, mocker):
        """Test that auth errors are not retried."""
        # Arrange
        mock_config_service.get_setting.side_effect = lambda key: {
            "openai_api_key": "sk-test123",
            "api_provider": "openai",
            "api_timeout": 30,
        }.get(key)

        mock_client = mocker.Mock()
        mock_client.chat.completions.create.side_effect = AUTHENTICATION_ERROR

        mocker.patch(
            "whisperbridge.core.api_manager.providers.openai.OpenAI",
            return_value=mock_client
        )

        # Act & Assert
        with pytest.raises(openai.AuthenticationError):
            api_manager.make_request_sync(
                APIProvider.OPENAI,
                model="gpt-5.4-mini",
                messages=[{"role": "user", "content": "Hello"}],
            )

        # Should only be called once (no retry for auth errors)
        assert mock_client.chat.completions.create.call_count == 1

    @pytest.mark.parametrize(
        ("failure", "expected_error", "expected_pauses"),
        [
            pytest.param("server-error", openai.InternalServerError, [1, 2], id="server-error-retried"),
            pytest.param("timeout", openai.APITimeoutError, [], id="timeout-not-retried"),
        ],
    )
    def test_make_request_sync_retries_are_not_multiplied_by_the_real_openai_client(
        self, api_manager, mock_config_service, mocker, failure, expected_error, expected_pauses
    ):
        """Only make_request_sync retries; the OpenAI client underneath must not repeat the request."""
        mock_config_service.get_setting.side_effect = lambda key: {
            "openai_api_key": "sk-" + "a" * 48,
            "api_provider": "openai",
            "api_timeout": 30,
        }.get(key)

        def send(transport, request):
            if failure == "timeout":
                raise httpx.ReadTimeout("The read operation timed out", request=request)
            return httpx.Response(500, json={"error": {"message": "boom"}}, request=request)

        send_request = mocker.patch.object(httpx.HTTPTransport, "handle_request", autospec=True, side_effect=send)
        sleep = mocker.patch("time.sleep")

        with pytest.raises(expected_error):
            api_manager.make_request_sync(
                APIProvider.OPENAI,
                model="gpt-5.4-mini",
                messages=[{"role": "user", "content": "Hello"}],
            )

        assert [pause.args[0] for pause in sleep.call_args_list] == expected_pauses
        assert send_request.call_count == len(expected_pauses) + 1


class TestTranslationRequests:
    """Tests for make_translation_request method."""

    def test_make_translation_request_openai(self, openai_manager, mock_openai_client):
        """Test translation request through OpenAI."""
        messages = [{"role": "user", "content": "Translate this"}]

        # Act
        response = openai_manager.make_translation_request(
            messages=messages,
            model_hint="gpt-5.4-mini",
        )

        # Assert
        assert response is not None
        assert mock_openai_client.chat.completions.create.call_args.kwargs["model"] == "gpt-5.4-mini"

    def test_make_translation_request_deepl(self, deepl_manager, mock_deepl_client):
        """Test translation request through DeepL."""
        messages = [{"role": "user", "content": "Translate this"}]

        # Act
        response = deepl_manager.make_translation_request(
            messages=messages,
            target_lang="DE",
            source_lang="EN",
        )

        # Assert
        assert response is mock_deepl_client.client.chat.completions.create.return_value
        mock_deepl_client.client.chat.completions.create.assert_called_once_with(
            messages=messages, target_lang="DE", source_lang="EN"
        )
class TestVisionRequests:
    """Tests for make_vision_request method."""

    def test_make_vision_request_openai(self, openai_manager, mock_openai_client):
        """Test vision request through OpenAI."""
        messages = [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "Describe this image"},
                    {"type": "image_url", "image_url": {"url": "data:image/png;base64,abc123"}},
                ],
            }
        ]

        # Act
        response = openai_manager.make_vision_request(
            messages=messages,
            model_hint="gpt-5.4-mini",
        )

        # Assert
        assert response is not None
        assert mock_openai_client.chat.completions.create.call_args.kwargs["model"] == "gpt-5.4-mini"

    def test_make_vision_request_google(self, google_manager, mock_google_client):
        """Test vision request through Google."""
        messages = [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "Describe this image"},
                    {"type": "image_url", "image_url": {"url": "data:image/png;base64,abc123"}},
                ],
            }
        ]

        # Act
        response = google_manager.make_vision_request(
            messages=messages,
            model_hint="gemini-2.5-flash",
        )

        # Assert
        assert response is not None
        assert mock_google_client.chat.completions.create.call_args.kwargs["model"] == "gemini-2.5-flash"

    def test_make_vision_request_unsupported_provider(self, deepl_manager):
        """Test that vision request fails for DeepL provider."""
        messages = [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "Describe this image"},
                    {"type": "image_url", "image_url": {"url": "data:image/png;base64,abc123"}},
                ],
            }
        ]

        # Act & Assert
        with pytest.raises(ValueError, match="DeepL cannot read text in images"):
            deepl_manager.make_vision_request(
                messages=messages,
                model_hint="",
            )


class TestExtractTextFromResponse:
    """The answer of the model, in the format of the OpenAI client."""

    @pytest.mark.parametrize(
        ("choices", "text"),
        [
            ([{"message": {"role": "assistant", "content": "Hello"}, "finish_reason": "stop", "index": 0}], "Hello"),
            ([{"message": {"role": "assistant", "content": None}, "finish_reason": "stop", "index": 0}], ""),
            ([], ""),
        ],
    )
    def test_text_of_the_answer(self, api_manager, choices, text):
        response = ChatCompletion.model_validate(
            {"id": "1", "object": "chat.completion", "created": 0, "model": "m", "choices": choices}
        )

        assert api_manager.extract_text_from_response(response) == text

    @pytest.mark.parametrize("reason", ["length", "content_filter"])
    @pytest.mark.parametrize(("content", "text"), [("half", "half"), (None, "")])
    def test_answer_the_model_did_not_finish(self, api_manager, reason, content, text):
        choice = {"message": {"role": "assistant", "content": content}, "finish_reason": reason, "index": 0}
        response = ChatCompletion.model_validate(
            {"id": "1", "object": "chat.completion", "created": 0, "model": "m", "choices": [choice]}
        )

        with pytest.raises(IncompleteAnswer) as raised:
            api_manager.extract_text_from_response(response)

        assert (raised.value.text, raised.value.reason) == (text, reason)


class TestGetAvailableModelsSync:
    """Tests for get_available_models_sync method."""

    def test_get_available_models_sync(self, openai_manager, mock_openai_client, mocker):
        """Test getting available models through sync method."""
        # Setup models response
        mock_model = mocker.Mock()
        mock_model.id = "gpt-5.7"
        mock_models_response = mocker.Mock()
        mock_models_response.data = [mock_model]
        mock_openai_client.models.list.return_value = mock_models_response

        # Act
        models = openai_manager.get_available_models_sync(APIProvider.OPENAI)

        # Assert
        assert models == ["gpt-5.7"]


class TestAPIManagerHelperMethods:
    """Targeted tests for APIManager helper methods."""

    def test_resolve_provider_with_a_key(self, api_manager, config_openai):
        assert api_manager._resolve_provider() == APIProvider.OPENAI

    def test_resolve_provider_raises_on_invalid_provider(self, api_manager, mock_config_service):
        """Test that provider resolution fails for an unknown provider value."""
        mock_config_service.get_setting.side_effect = lambda key: {
            "api_provider": "not-a-provider",
        }.get(key)

        with pytest.raises(RuntimeError):
            api_manager._resolve_provider()

    def test_resolve_provider_raises_without_a_key(self, api_manager, mock_config_service):
        mock_config_service.get_setting.side_effect = lambda key: {
            "api_provider": "openai",
        }.get(key)

        with pytest.raises(RuntimeError):
            api_manager._resolve_provider()

    def test_resolve_model_llm_missing_raises(self, api_manager):
        """Test that LLM model resolution raises when model selection is empty."""
        with pytest.raises(ValueError, match="missing"):
            api_manager._resolve_model("  ", missing_message="missing")

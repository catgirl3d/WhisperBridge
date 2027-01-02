"""
Tests for ModelManager class in api_manager.models module.

This module tests model management functionality including:
- Getting available models from cache/API
- Temporary API key handling
- Model filtering
- Default model retrieval
- Fallback model retrieval
"""

import httpx
import openai
import pytest

from whisperbridge.core.api_manager.models import ModelManager
from whisperbridge.core.provider_catalog import APIProvider


@pytest.fixture
def mock_provider_registry(mocker):
    """Create a mock ProviderRegistry for testing."""
    registry = mocker.Mock()
    registry.get_client = mocker.Mock(return_value=None)
    registry.is_current = lambda client: client is registry.get_client.return_value
    return registry


@pytest.fixture
def model_manager(mock_provider_registry):
    """Create a ModelManager instance for testing."""
    return ModelManager(mock_provider_registry)


class TestModelMemoryCache:
    """Unit tests for the in-memory model cache inside ModelManager."""

    def test_missing_provider_returns_none(self, model_manager):
        assert model_manager.get_cached_models("google") is None

    def test_clear_cached_models(self, model_manager):
        model_manager._models_cache["openai"] = ["gpt-5.4-mini"]
        model_manager._models_cache["google"] = ["gemini-2.0-flash"]

        model_manager.clear_cached_models()

        assert model_manager.get_cached_models("openai") is None
        assert model_manager.get_cached_models("google") is None


class TestGetAvailableModels:
    """Tests for get_available_models method."""

    def test_get_available_models_from_cache(self, model_manager, mock_provider_registry, mocker):
        """A list that is already here is not requested again."""
        mock_client = mocker.Mock()
        mock_client.models.list.return_value.data = [mocker.Mock(id="gpt-5.4-mini")]
        mock_provider_registry.get_client.return_value = mock_client

        first = model_manager.get_available_models(APIProvider.OPENAI)
        second = model_manager.get_available_models(APIProvider.OPENAI)

        assert first == second == ["gpt-5.4-mini"]
        mock_client.models.list.assert_called_once_with()

    def test_empty_list_is_requested_again(self, model_manager, mock_provider_registry, mocker):
        mock_client = mocker.Mock()
        mock_client.models.list.side_effect = [
            mocker.Mock(data=[]),
            mocker.Mock(data=[mocker.Mock(id="gpt-5.4-mini")]),
        ]
        mock_provider_registry.get_client.return_value = mock_client

        assert model_manager.get_available_models(APIProvider.OPENAI) == []
        assert model_manager.get_available_models(APIProvider.OPENAI) == ["gpt-5.4-mini"]

    def test_get_available_models_from_api(self, model_manager, mock_provider_registry, mocker):
        """OpenAI API results retain only current models and cache those results."""
        mock_client = mocker.Mock()
        mock_models_response = mocker.Mock()
        mock_models_response.data = [
            mocker.Mock(id="gpt-5.3"),
            mocker.Mock(id="gpt-5.6-luna"),
            mocker.Mock(id="omni-moderation-latest"),
            mocker.Mock(id="gpt-5.4-mini"),
        ]
        mock_client.models.list.return_value = mock_models_response
        mock_provider_registry.get_client.return_value = mock_client

        result_models = model_manager.get_available_models(APIProvider.OPENAI)

        assert result_models == ["gpt-5.6-luna", "gpt-5.4-mini"]
        assert model_manager.get_cached_models("openai") == ["gpt-5.6-luna", "gpt-5.4-mini"]

    def test_get_available_models_hides_latest_aliases_and_keeps_supported_chatgpt_models(
        self, model_manager, mock_provider_registry, mocker
    ):
        """The picker retains supported named ChatGPT models but excludes latest aliases."""
        mock_client = mocker.Mock()
        mock_client.models.list.return_value.data = [
            mocker.Mock(id="gpt-5.3"),
            mocker.Mock(id="gpt-5.4-mini"),
            mocker.Mock(id="gpt-5.7-latest"),
            mocker.Mock(id="chatgpt-5.6"),
            mocker.Mock(id="chatgpt-5.6-latest"),
        ]
        mock_provider_registry.get_client.return_value = mock_client

        result_models = model_manager.get_available_models(APIProvider.OPENAI)

        assert result_models == ["chatgpt-5.6", "gpt-5.4-mini"]
        assert model_manager.get_cached_models("openai") == ["chatgpt-5.6", "gpt-5.4-mini"]

    def test_get_available_google_models(self, model_manager, mock_provider_registry, mocker):
        """Only Gemini models are offered, without the excluded ones."""
        mock_client = mocker.Mock()
        mock_client.models.list.return_value.data = [
            mocker.Mock(id="gemini-2.5-pro"),
            mocker.Mock(id="gemma-3-27b-it"),
            mocker.Mock(id="gemini-embedding-001"),
            mocker.Mock(id="gemini-2.5-flash"),
        ]
        mock_provider_registry.get_client.return_value = mock_client

        result_models = model_manager.get_available_models(APIProvider.GOOGLE)

        assert result_models == ["gemini-2.5-flash", "gemini-2.5-pro"]

    def test_get_available_models_with_temp_key(self, model_manager, mock_provider_registry, mocker):
        """Temporary OpenAI fetch applies the current-model policy."""
        mock_client = mocker.Mock()
        mock_models_response = mocker.Mock()
        mock_models_response.data = [mocker.Mock(id="gpt-5.3")]
        mock_client.models.list.return_value = mock_models_response
        mock_openai_client_factory = mocker.patch(
            "whisperbridge.core.api_manager.providers.openai.OpenAI",
            return_value=mock_client,
        )

        result_models = model_manager.get_available_models(
            APIProvider.OPENAI,
            temp_api_key="sk-temp123",
        )

        assert result_models == []
        mock_openai_client_factory.assert_called_once()
        assert model_manager.get_cached_models("openai") is None

    def test_get_available_models_with_temp_key_applies_openai_filters_and_ranking(
        self, model_manager, mock_provider_registry, mocker
    ):
        """Temporary OpenAI fetch uses exclusion, policy, and ranking rules, but not the list of the saved key."""
        model_manager._models_cache["openai"] = ["gpt-5.4-mini"]
        mock_client = mocker.Mock()
        mock_models_response = mocker.Mock()
        mock_models_response.data = [
            mocker.Mock(id="gpt-5.4-audio-preview"),
            mocker.Mock(id="whisper-1"),
            mocker.Mock(id="omni-moderation-latest"),
            mocker.Mock(id="gpt-5.6-luna"),
        ]
        mock_client.models.list.return_value = mock_models_response
        mock_openai_client_factory = mocker.patch(
            "whisperbridge.core.api_manager.providers.openai.OpenAI",
            return_value=mock_client,
        )

        result_models = model_manager.get_available_models(
            APIProvider.OPENAI,
            temp_api_key="sk-temp123",
        )

        assert result_models == ["gpt-5.6-luna"]
        mock_openai_client_factory.assert_called_once()
        assert model_manager.get_cached_models("openai") == ["gpt-5.4-mini"]

    @pytest.mark.parametrize(("provider", "key", "error"), [
        (APIProvider.OPENAI, "sk-" + "a" * 48, openai.APITimeoutError),
        (APIProvider.GOOGLE, "AIza" + "a" * 35, httpx.ReadTimeout),
    ])
    def test_check_of_a_typed_key_sends_one_request(self, model_manager, mocker, provider, key, error):
        """The user is waiting: the client must not repeat the request on its own."""
        send = mocker.patch.object(
            httpx.HTTPTransport, "handle_request", autospec=True, side_effect=httpx.ReadTimeout("The read operation timed out")
        )
        mocker.patch("time.sleep")

        with pytest.raises(error):
            model_manager.get_available_models(provider, temp_api_key=key)

        [call] = send.call_args_list
        request = call.args[1]
        assert key in request.headers.get("authorization", request.headers.get("x-goog-api-key"))
        assert request.extensions["timeout"]["read"] == 10

    def test_listing_with_a_typed_key_creates_no_client_of_the_saved_key(self, model_manager, mock_provider_registry, mocker):
        create = mocker.patch("whisperbridge.core.api_manager.models.create_client")
        create.return_value.models.list.return_value.data = [mocker.Mock(id="gpt-5.4-mini")]

        assert model_manager.get_available_models(APIProvider.OPENAI, temp_api_key="sk-typed") == ["gpt-5.4-mini"]

        mock_provider_registry.get_client.assert_not_called()

    def test_custom_provider_listing_uses_the_typed_base_url(self, model_manager, mocker):
        client = mocker.Mock()
        client.models.list.return_value.data = [mocker.Mock(id="anthropic/claude-sonnet"), mocker.Mock(id="gpt-4o-mini")]
        factory = mocker.patch(
            "whisperbridge.core.api_manager.providers.openai.OpenAI",
            return_value=client,
        )

        models = model_manager.get_available_models(
            APIProvider.CUSTOM,
            temp_api_key="any-key",
            temp_base_url="https://api.example.test/v1/chat/completions/",
        )

        assert models == ["anthropic/claude-sonnet", "gpt-4o-mini"]
        assert factory.call_args.kwargs["base_url"] == "https://api.example.test/v1"
        assert factory.call_args.kwargs["api_key"] == "any-key"

    def test_get_available_models_without_a_client(self, model_manager):
        """Without a client the cached list is not used either."""
        # Arrange
        model_manager._models_cache[APIProvider.GOOGLE.value] = ["stale-model"]

        # Act & Assert
        with pytest.raises(RuntimeError, match="There is no Google client"):
            model_manager.get_available_models(APIProvider.GOOGLE)


class TestApplyFilters:
    """Tests for provider exclusion and ordering behavior."""

    def test_only_current_gpt_models_are_offered(self, model_manager):
        """With the real exclusions: no other kinds, old versions, snapshots, or models without Chat Completions."""
        others = [
            "whisper-1", "omni-moderation-latest", "text-embedding-3-large", "gpt-image-2", "gpt-realtime-2",
            "gpt-3.5-turbo", "gpt-4o-mini", "gpt-4.1", "gpt-5.2", "chatgpt-4o-latest",
            "gpt-5.5-2026-04-23", "gpt-6-luna-2027-01-05", "gpt-5.5-pro", "chatgpt-5.6-latest", "gpt-5.4-audio-preview",
        ]

        result = model_manager.apply_filters(APIProvider.OPENAI, [*others, "gpt-6-luna", "chatgpt-5.6"])

        assert result == ["gpt-6-luna", "chatgpt-5.6"]

    def test_openai_models_are_sorted_by_version(self, model_manager):
        """The newest first, within a version nano, mini, then by name. Versions are numbers: 10 is newer than 6."""
        expected = [
            "gpt-10", "gpt-6.3-astra", "gpt-6.2-astra", "gpt-6.2-sol", "gpt-6-luna", "gpt-6-sol",
            "gpt-5.6", "gpt-5.6-luna", "gpt-5.5", "gpt-5.4-nano", "gpt-5.4-mini", "gpt-5.4",
        ]

        assert model_manager.apply_filters(APIProvider.OPENAI, sorted(expected)) == expected

    def test_custom_provider_models_are_shown_as_the_service_names_them(self, model_manager):
        """A custom endpoint serves any models, so none are filtered out."""
        models = ["openai/gpt-4o-mini", "anthropic/claude-sonnet", "llama-3.3-70b-instruct"]

        assert model_manager.apply_filters(APIProvider.CUSTOM, models) == [
            "anthropic/claude-sonnet", "llama-3.3-70b-instruct", "openai/gpt-4o-mini",
        ]

    def test_only_google_models_for_text_are_offered(self, model_manager):
        """With the real exclusions: no other families, no models for pictures, video, speech, robots or decisions."""
        others = [
            "gemma-4", "gemini-3-pro-image", "gemini-3.1-flash-lite-image", "gemini-nano-banana-3", "gemini-omni-1.2-flash",
            "gemini-3.5-transcribe", "gemini-transcribe-1", "gemini-decision-2", "gemini-3.8-flash-tts",
            "gemini-2.5-flash-native-audio-latest", "gemini-robotics-er-2-preview",
            "gemini-2.5-computer-use-preview-10-2025", "gemini-2.0-flash-001", "gemini-2.0-flash-exp",
            "gemini-2.5-flash-preview-05-20",
        ]

        result = model_manager.apply_filters(APIProvider.GOOGLE, [*others, "gemini-3.1-pro-preview", "gemini-4-neon"])

        assert result == ["gemini-4-neon", "gemini-3.1-pro-preview"]

    def test_google_models_are_sorted_by_version(self, model_manager):
        """The newest first, within a version flash, pro, then by name. Names without a version are last."""
        expected = [
            "gemini-10-pro", "gemini-4-carbon", "gemini-4-helium", "gemini-4-neon", "gemini-3.8-flash",
            "gemini-3.5-flash", "gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-3.1-pro-preview",
            "gemini-2.5-flash", "gemini-2.5-pro", "gemini-flash-latest", "gemini-pro-latest", "gemini-helium",
        ]

        assert model_manager.apply_filters(APIProvider.GOOGLE, sorted(expected)) == expected


class TestCredentialChangeGuard:
    """Tests for ignoring model results that belong to outdated credentials."""

    def test_cache_models_if_client_matches_writes_when_client_is_current(self, model_manager, mock_provider_registry, mocker):
        client = mocker.Mock()
        mock_provider_registry.get_client.return_value = client

        model_manager.cache_models_if_client_matches("openai", ["gpt-5.4-mini"], client)

        assert model_manager.get_cached_models("openai") == ["gpt-5.4-mini"]

    def test_cache_models_if_client_matches_skips_when_credentials_changed(self, model_manager, mock_provider_registry, mocker):
        model_manager._models_cache["google"] = ["gemini-2.0-flash"]
        mock_provider_registry.get_client.return_value = mocker.Mock()

        model_manager.cache_models_if_client_matches(
            "openai", ["stale-model"], mocker.Mock()
        )

        assert model_manager.get_cached_models("openai") is None
        assert model_manager.get_cached_models("google") == ["gemini-2.0-flash"]

    def test_result_from_old_client_is_not_cached_after_rebind(
        self, model_manager, mock_provider_registry, mocker
    ):
        """A fetch racing a reset must not poison the reset cache."""
        mock_client = mocker.Mock()
        response = mocker.Mock()
        response.data = [mocker.Mock(id="gpt-5.4-mini")]

        def fetch_models():
            mock_provider_registry.get_client.return_value = mocker.Mock()
            return response

        mock_client.models.list.side_effect = fetch_models
        mock_provider_registry.get_client.return_value = mock_client

        result_models = model_manager.get_available_models(APIProvider.OPENAI)

        assert result_models == ["gpt-5.4-mini"]
        assert model_manager.get_cached_models("openai") is None

"""Tests of the requests that APIManager builds."""
import pytest

from whisperbridge.core.api_manager import APIManager
from whisperbridge.core.provider_catalog import APIProvider
from whisperbridge.services.config_service import ConfigService


@pytest.fixture
def mock_config_service(mocker):
    """Create a mock config service."""
    config = mocker.Mock(spec=ConfigService)
    config.get_setting = mocker.Mock(return_value=None)
    return config


@pytest.fixture
def api_manager(mock_config_service, mocker):
    """Create an API manager instance for testing."""
    manager = APIManager(mock_config_service)
    manager._is_initialized = True  # Skip initialization for tests
    return manager


class TestTranslationRequestTokenIntegration:
    """Additional integration tests for translation requests."""

    def test_translation_request_omits_unconfigured_reasoning_effort(
        self, api_manager, mock_config_service, mocker
    ):
        """An unconfigured reasoning effort is omitted from the provider request."""
        mock_client = mocker.Mock()
        mock_response = mocker.Mock()
        mock_client.chat.completions.create.return_value = mock_response
        api_manager._providers._clients[APIProvider.OPENAI] = mock_client
        mock_config_service.get_setting.side_effect = lambda key: {
            "api_provider": "openai",
            "openai_reasoning_effort": "not_set",
        }.get(key)

        api_manager.make_translation_request(
            messages=[{"role": "user", "content": "Translate this"}],
            model_hint="gpt-5.4-mini",
        )

        kwargs = mock_client.chat.completions.create.call_args.kwargs
        assert "reasoning_effort" not in kwargs

    def test_translation_request_forwards_configured_reasoning_effort(
        self, api_manager, mock_config_service, mocker
    ):
        """A configured reasoning effort reaches the provider request unchanged."""
        mock_client = mocker.Mock()
        mock_response = mocker.Mock()
        mock_client.chat.completions.create.return_value = mock_response
        api_manager._providers._clients[APIProvider.OPENAI] = mock_client
        mock_config_service.get_setting.side_effect = lambda key: {
            "api_provider": "openai",
            "openai_reasoning_effort": "high",
        }.get(key)

        api_manager.make_translation_request(
            messages=[{"role": "user", "content": "Translate this"}],
            model_hint="gpt-5.4-mini",
        )

        kwargs = mock_client.chat.completions.create.call_args.kwargs
        assert kwargs["reasoning_effort"] == "high"


class TestAPIManagerHelperMethods:
    """Targeted tests for APIManager helper methods."""

    def test_resolve_provider_uses_config_and_client(self, api_manager, mock_config_service, mocker):
        """Test that provider resolution uses configured provider when a client exists."""
        api_manager._providers._clients[APIProvider.OPENAI] = mocker.Mock()
        mock_config_service.get_setting.side_effect = lambda key: {
            "api_provider": "openai",
        }.get(key)

        assert api_manager._resolve_provider() == APIProvider.OPENAI

    def test_resolve_provider_raises_on_invalid_provider(self, api_manager, mock_config_service):
        """Test that provider resolution fails for an unknown provider value."""
        mock_config_service.get_setting.side_effect = lambda key: {
            "api_provider": "not-a-provider",
        }.get(key)

        with pytest.raises(RuntimeError):
            api_manager._resolve_provider()

    def test_resolve_provider_raises_when_client_missing(self, api_manager, mock_config_service):
        """Test that provider resolution fails when provider is configured but client is missing."""
        # Ensure client is missing
        api_manager._providers.clear()
        mock_config_service.get_setting.side_effect = lambda key: {
            "api_provider": "openai",
        }.get(key)

        with pytest.raises(RuntimeError):
            api_manager._resolve_provider()

    def test_resolve_model_llm_missing_raises(self, api_manager):
        """Test that LLM model resolution raises when model selection is empty."""
        with pytest.raises(ValueError, match="missing"):
            api_manager._resolve_model("  ", missing_message="missing")

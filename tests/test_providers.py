"""
Tests for ProviderRegistry class in api_manager.providers module.

This module tests provider management functionality including:
- Provider initialization with and without keys
- Client retrieval
- Provider clearing
- DeepL plan parameter handling
- Simultaneous provider initialization
"""

import httpx
import openai
import pytest

from whisperbridge.core.api_manager.providers import ProviderRegistry
from whisperbridge.core.provider_catalog import APIProvider
from whisperbridge.services.config_service import config_service


class TestProviderInitialization:
    """Tests for provider initialization."""

    def test_initialize_with_valid_openai_key(self, mock_config_service, mocker):
        """Test successful initialization of OpenAI provider with valid key."""
        # Arrange
        mock_config_service.get_setting.side_effect = lambda key: {
            "openai_api_key": "sk-test123",
            "api_timeout": 30,
        }.get(key)

        mock_client = mocker.Mock()
        mocker.patch(
            "whisperbridge.core.api_manager.providers.openai.OpenAI",
            return_value=mock_client
        )

        # Act
        registry = ProviderRegistry(mock_config_service)
        registry.initialize_all()

        # Assert
        assert registry.is_provider_available(APIProvider.OPENAI) is True
        assert registry.get_client(APIProvider.OPENAI) == mock_client

    def test_initialize_without_api_keys(self, mock_config_service, mocker):
        """Test behavior when no API keys are configured."""
        # Arrange - config returns None for all keys
        mock_config_service.get_setting.return_value = None

        # Act
        registry = ProviderRegistry(mock_config_service)
        registry.initialize_all()

        # Assert
        assert registry.has_any_clients() is False
        assert registry.is_provider_available(APIProvider.OPENAI) is False
        assert registry.is_provider_available(APIProvider.GOOGLE) is False
        assert registry.is_provider_available(APIProvider.DEEPL) is False


class TestClientRetrieval:
    """Tests for client retrieval."""

    def test_get_client_for_initialized_provider(self, mock_config_service, mocker):
        """Test getting client for an initialized provider."""
        # Arrange
        mock_config_service.get_setting.side_effect = lambda key: {
            "openai_api_key": "sk-test123",
            "api_timeout": 30,
        }.get(key)

        mock_client = mocker.Mock()
        mocker.patch(
            "whisperbridge.core.api_manager.providers.openai.OpenAI",
            return_value=mock_client
        )

        registry = ProviderRegistry(mock_config_service)
        registry.initialize_all()

        # Act
        client = registry.get_client(APIProvider.OPENAI)

        # Assert
        assert client is not None
        assert client == mock_client

    def test_get_client_for_uninitialized_provider(self, mock_config_service):
        """Test getting client returns None for uninitialized provider."""
        # Arrange
        mock_config_service.get_setting.return_value = None
        registry = ProviderRegistry(mock_config_service)
        registry.initialize_all()

        # Act
        client = registry.get_client(APIProvider.GOOGLE)

        # Assert
        assert client is None


class TestProviderClearing:
    """Tests for provider clearing operations."""

    def test_clear_all_providers(self, mock_config_service, mocker):
        """Test clearing all registered providers."""
        # Arrange
        mock_config_service.get_setting.side_effect = lambda key: {
            "openai_api_key": "sk-test123",
            "google_api_key": "AIzatest123",
            "api_timeout": 30,
        }.get(key)

        mock_openai_client = mocker.Mock()
        mock_google_client = mocker.Mock()
        mocker.patch(
            "whisperbridge.core.api_manager.providers.openai.OpenAI",
            return_value=mock_openai_client
        )
        mocker.patch(
            "whisperbridge.core.api_manager.providers.GoogleChatClientAdapter",
            return_value=mock_google_client
        )

        registry = ProviderRegistry(mock_config_service)
        registry.initialize_all()
        assert registry.has_any_clients() is True
        # Act
        registry.clear()

        # Assert
        assert registry.has_any_clients() is False
        assert registry.get_client(APIProvider.OPENAI) is None
        assert registry.get_client(APIProvider.GOOGLE) is None


class TestDeepLPlanParameter:
    """Tests for DeepL plan parameter handling."""

    def test_deepl_plan_parameter(self, mock_config_service, mocker):
        """Test that DeepL plan parameter is passed correctly."""
        # Arrange
        mock_config_service.get_setting.side_effect = lambda key: {
            "deepl_api_key": "12345678-1234-1234-1234-123456789012:fx",
            "deepl_plan": "pro",
            "api_timeout": 30,
        }.get(key)

        mock_deepl_client = mocker.Mock()
        deepl_init_mock = mocker.patch(
            "whisperbridge.core.api_manager.providers.DeepLClientAdapter",
            return_value=mock_deepl_client
        )

        # Act
        registry = ProviderRegistry(mock_config_service)
        registry.initialize_all()

        # Assert
        assert registry.is_provider_available(APIProvider.DEEPL) is True
        deepl_init_mock.assert_called_once()
        call_kwargs = deepl_init_mock.call_args.kwargs
        assert call_kwargs.get("plan") == "pro"


class TestSimultaneousInitialization:
    """Tests for simultaneous provider initialization."""

    def test_initialize_all_providers_simultaneously(self, mock_config_service, mocker):
        """Test that all providers can be initialized together."""
        # Arrange
        mock_config_service.get_setting.side_effect = lambda key: {
            "openai_api_key": "sk-test123",
            "google_api_key": "AIzatest123",
            "deepl_api_key": "12345678-1234-1234-1234-123456789012:fx",
            "deepl_plan": "free",
            "api_timeout": 30,
        }.get(key)

        mock_openai_client = mocker.Mock()
        mock_google_client = mocker.Mock()
        mock_deepl_client = mocker.Mock()

        mocker.patch(
            "whisperbridge.core.api_manager.providers.openai.OpenAI",
            return_value=mock_openai_client
        )
        mocker.patch(
            "whisperbridge.core.api_manager.providers.GoogleChatClientAdapter",
            return_value=mock_google_client
        )
        mocker.patch(
            "whisperbridge.core.api_manager.providers.DeepLClientAdapter",
            return_value=mock_deepl_client
        )

        # Act
        registry = ProviderRegistry(mock_config_service)
        registry.initialize_all()

        # Assert
        assert registry.is_provider_available(APIProvider.OPENAI) is True
        assert registry.is_provider_available(APIProvider.GOOGLE) is True
        assert registry.is_provider_available(APIProvider.DEEPL) is True
        assert registry.has_any_clients() is True


KEYS = {
    APIProvider.OPENAI: "sk-" + "a" * 48,
    APIProvider.GOOGLE: "AQ." + "a" * 50,
    APIProvider.DEEPL: "12345678-1234-1234-1234-123456789012:fx",
}


@pytest.mark.parametrize("provider", APIProvider)
def test_client_uses_the_key_and_the_timeout_from_the_settings(mocker, provider):
    """The clients are real; only the HTTP transport is fake."""
    config_service.update_settings({f"{provider.value}_api_key": KEYS[provider], "api_timeout": 17})
    send = mocker.patch.object(httpx.HTTPTransport, "handle_request", autospec=True, side_effect=httpx.ConnectTimeout("stop"))
    registry = ProviderRegistry(config_service)
    registry.initialize_all()
    model = {} if provider == APIProvider.DEEPL else {"model": "m"}

    with pytest.raises((openai.APITimeoutError, httpx.ConnectTimeout)):
        registry.get_client(provider).chat.completions.create(messages=[{"role": "user", "content": "hi"}], **model)

    [call] = send.call_args_list
    request = call.args[1]
    assert any(KEYS[provider] in value for value in request.headers.values())
    assert request.extensions["timeout"]["read"] == 17


def test_client_that_cannot_be_created_does_not_stop_the_others(mocker):
    config_service.update_settings({
        "openai_api_key": KEYS[APIProvider.OPENAI],
        "deepl_api_key": KEYS[APIProvider.DEEPL],
    })
    mocker.patch("whisperbridge.core.api_manager.providers.openai.OpenAI", side_effect=RuntimeError("no certificates"))
    registry = ProviderRegistry(config_service)

    registry.initialize_all()

    assert not registry.is_provider_available(APIProvider.OPENAI)
    assert registry.is_provider_available(APIProvider.DEEPL)


KEY_LOOKS = {
    APIProvider.OPENAI: ["sk-" + "a" * 48, "sk-proj-" + "a" * 156, "sk-svcacct-" + "a" * 156],
    APIProvider.GOOGLE: ["AQ." + "a" * 50, "AIza" + "a" * 35],
    APIProvider.DEEPL: ["12345678-1234-1234-1234-123456789abc", "12345678-1234-1234-1234-123456789abc:fx"],
}


@pytest.mark.parametrize("owner, key", [(owner, key) for owner, keys in KEY_LOOKS.items() for key in keys])
def test_key_in_all_fields_is_used_only_by_its_own_provider(mocker, owner, key):
    create_client = mocker.patch("whisperbridge.core.api_manager.providers.create_client")
    config_service.update_settings({f"{provider.value}_api_key": key for provider in APIProvider})
    create_client.reset_mock()  # update_settings already reinitializes the app's manager with these keys

    ProviderRegistry(config_service).initialize_all()

    assert [call.args for call in create_client.call_args_list] == [(owner, key)]


@pytest.mark.parametrize("key", ["AQx" + "a" * 50, "my sk-key", "12345678-1234", "a" * 40])
def test_text_that_is_no_key_is_used_by_nobody(mocker, loguru_caplog, key):
    create_client = mocker.patch("whisperbridge.core.api_manager.providers.create_client")
    config_service.update_settings({f"{provider.value}_api_key": key for provider in APIProvider})

    ProviderRegistry(config_service).initialize_all()

    create_client.assert_not_called()
    logged = [record.getMessage() for record in loguru_caplog.records]
    assert [f"Invalid {provider.label} API key format" in logged for provider in APIProvider] == [True] * 3
    assert key not in " ".join(logged)

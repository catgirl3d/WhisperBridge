"""Clients of the API providers."""

from typing import Any, Dict, Optional

import openai
from loguru import logger

from ...providers.deepl_adapter import DeepLClientAdapter
from ...providers.google_chat_adapter import GoogleChatClientAdapter
from ..config import validate_api_key_format
from ..provider_catalog import APIProvider


def create_client(provider: APIProvider, api_key: str, timeout: int, deepl_plan: str = "free") -> Any:
    """Create a client that sends every request once. The retries are up to make_request_sync."""
    if provider == APIProvider.OPENAI:
        return openai.OpenAI(api_key=api_key, timeout=timeout, max_retries=0)
    if provider == APIProvider.GOOGLE:
        return GoogleChatClientAdapter(api_key=api_key, timeout=timeout)
    return DeepLClientAdapter(api_key=api_key, timeout=timeout, plan=deepl_plan)


class ProviderRegistry:
    """Clients of the providers that have an API key in the settings."""

    def __init__(self, config_service):
        self._clients: Dict[APIProvider, Any] = {}
        self._config = config_service

    def initialize_all(self) -> None:
        """Create the clients of all providers, so that switching between them needs no restart."""
        for provider in APIProvider:
            self._initialize(provider)

    def _initialize(self, provider: APIProvider) -> None:
        api_key = self._config.get_setting(f"{provider.value}_api_key")
        if not api_key:
            logger.info(f"{provider.label} API key is not set")
            return
        if not validate_api_key_format(api_key, provider.value):
            logger.error(f"Invalid {provider.label} API key format")
            return
        try:
            self._clients[provider] = create_client(
                provider,
                api_key,
                timeout=self._config.get_setting("api_timeout"),
                deepl_plan=self._config.get_setting("deepl_plan"),
            )
            logger.info(f"{provider.label} client initialized")
        except Exception as e:
            logger.error(f"Failed to create the {provider.label} client: {e}")

    def get_client(self, provider: APIProvider) -> Optional[Any]:
        """
        Get the client for a specific provider.

        Args:
            provider: The API provider to get the client for.

        Returns:
            The provider client if available, None otherwise.
        """
        return self._clients.get(provider)

    def is_provider_available(self, provider: APIProvider) -> bool:
        """
        Check if a provider is available.

        Args:
            provider: The API provider to check.

        Returns:
            True if the provider has an initialized client, False otherwise.
        """
        return provider in self._clients

    def has_any_clients(self) -> bool:
        """
        Check if any API clients are configured.

        Returns:
            True if at least one provider has an initialized client, False otherwise.
        """
        return bool(self._clients)

    def clear(self) -> None:
        """Clear all registered providers."""
        self._clients.clear()


__all__ = [
    "ProviderRegistry",
    "create_client",
]

"""Clients of the API providers."""

import threading
from typing import Any, Dict, Optional

import openai
from loguru import logger

from ...providers.deepl_adapter import DeepLClientAdapter
from ...providers.google_chat_adapter import GoogleChatClientAdapter
from ..config import normalize_base_url
from ..provider_catalog import APIProvider


def create_client(
    provider: APIProvider, api_key: str, timeout: int, deepl_plan: str = "free", base_url: Optional[str] = None
) -> Any:
    """Create a client that sends every request once. The retries are up to make_request_sync."""
    if provider == APIProvider.OPENAI:
        return openai.OpenAI(api_key=api_key, timeout=timeout, max_retries=0)
    if provider == APIProvider.CUSTOM:
        if not base_url:
            raise ValueError("The Custom provider has no Base URL. Set it in the settings.")
        return openai.OpenAI(api_key=api_key, base_url=normalize_base_url(base_url), timeout=timeout, max_retries=0)
    if provider == APIProvider.GOOGLE:
        return GoogleChatClientAdapter(api_key=api_key, timeout=timeout)
    return DeepLClientAdapter(api_key=api_key, timeout=timeout, plan=deepl_plan)


class ProviderRegistry:
    """Clients of the providers that have an API key in the settings.

    A client is created when it is first needed, because that takes up to 3 seconds.
    """

    def __init__(self, config_service):
        self._clients: Dict[APIProvider, Any] = {}
        self._config = config_service
        self._creating = threading.Lock()  # requests that come at once must share one client

    def has_key(self, provider: APIProvider) -> bool:
        """Whether the settings have a key of this provider."""
        api_key = self._config.get_setting(f"{provider.value}_api_key")
        return bool(api_key) and provider.accepts_key(api_key)

    def get_client(self, provider: APIProvider) -> Optional[Any]:
        """The client of the provider, None if there is no key. Raises the error of the library if it cannot be created."""
        with self._creating:
            clients = self._clients  # taken before the key is read: a client of an old key must not get into the dict after clear()
            if provider not in clients and self.has_key(provider):
                clients[provider] = create_client(
                    provider,
                    self._config.get_setting(f"{provider.value}_api_key"),
                    timeout=self._config.get_setting("api_timeout"),
                    deepl_plan=self._config.get_setting("deepl_plan"),
                    base_url=self._config.get_setting("custom_base_url"),
                )
                logger.info(f"{provider.label} client created")
            return clients.get(provider)

    def is_current(self, client: Any) -> bool:
        """Whether this client belongs to the current settings."""
        return client in self._clients.values()

    def clear(self) -> None:
        """Forget the clients. Does not wait for one that is being created: the main thread calls this."""
        self._clients = {}


__all__ = [
    "ProviderRegistry",
    "create_client",
]

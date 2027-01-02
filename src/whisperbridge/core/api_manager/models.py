"""
Model management for the API Manager package.

This module provides the ModelManager class for listing and filtering
available models from API providers, backed by an in-memory cache.
"""

import threading

from typing import Dict, List, Optional

from loguru import logger

from ..config import (
    GOOGLE_MODEL_EXCLUDE_DEFAULT,
    OPENAI_MODEL_EXCLUDE_DEFAULT,
    filter_openai_model_selection,
    model_version,
)
from ..provider_catalog import APIProvider
from .providers import create_client


class ModelManager:
    """
    Manager for listing and filtering available models.

    This class handles fetching models from API providers with an
    in-memory session cache and filtering.
    """

    def __init__(self, provider_registry):
        """
        Initialize the ModelManager.

        Args:
            provider_registry: ProviderRegistry for accessing provider clients.
        """
        self._providers = provider_registry
        self._models_cache: Dict[str, List[str]] = {}
        self._cache_lock = threading.Lock()

    def get_cached_models(self, provider: str) -> Optional[List[str]]:
        """
        Return the cached model list for a provider.

        Args:
            provider: Provider identifier (e.g., "openai", "google").

        Returns:
            Cached list of model IDs, or None when missing.
        """
        with self._cache_lock:
            return self._models_cache.get(provider)

    def clear_cached_models(self) -> None:
        """Forget the model lists: they belong to the keys that were in use."""
        with self._cache_lock:
            self._models_cache.clear()

    def cache_models_if_client_matches(self, provider: str, models: List[str], client) -> None:
        """
        Store a model list only while `client` is still the provider's active client.

        The client of a key that is only being tried out never is, so its list is not stored.
        The registry lookup and the mutation happen under one lock, so a
        concurrent reset() cannot interleave between them and let an
        outdated result poison the reset cache.

        Args:
            provider: Provider identifier (e.g., "openai", "google").
            models: List of model names to cache.
            client: The client instance that produced the result.
        """
        with self._cache_lock:
            if self._providers.is_current(client):
                self._models_cache[provider] = models

    @staticmethod
    def _newest_first(model_ids: List[str], preferred: tuple[str, ...]) -> List[str]:
        """The newest version first, names without a version last. Within a version: by the preferred words, then by name."""
        def rank(model_id: str) -> tuple:
            major, minor = model_version(model_id) or (0, 0)
            kind = next((i for i, word in enumerate(preferred) if word in model_id), len(preferred))
            return (-major, -minor, kind, model_id)

        return sorted(model_ids, key=rank)

    def apply_filters(self, provider: APIProvider, model_ids: List[str]) -> List[str]:
        """The models that can be chosen in the settings, the newest ones first."""
        if provider == APIProvider.CUSTOM:
            return sorted(model_ids, key=str.lower)
        if provider == APIProvider.OPENAI:
            excluded_words = OPENAI_MODEL_EXCLUDE_DEFAULT
            candidates = filter_openai_model_selection(model_ids)
            preferred = ("nano", "mini")
        else:
            excluded_words = GOOGLE_MODEL_EXCLUDE_DEFAULT
            candidates = [m for m in model_ids if m.startswith("gemini-")]
            preferred = ("flash", "pro")

        models = [m for m in candidates if not any(word in m for word in excluded_words)]
        return self._newest_first(models, preferred)

    def get_available_models(
        self, provider: APIProvider, temp_api_key: Optional[str] = None, temp_base_url: Optional[str] = None
    ) -> List[str]:
        """
        Get list of available models from API provider.

        Args:
            provider: The API provider to query.
            temp_api_key: If provided, use this key for a one-off request
                          instead of the configured client.
            temp_base_url: Base URL of the custom provider that goes together with temp_api_key.

        Returns:
            The models to choose from.

        Raises:
            RuntimeError: If there is no client for the saved key.
            The error of the provider's library if the request fails.
        """
        if temp_api_key:
            logger.debug(f"Creating temporary client for {provider.value} using provided settings.")
            client = create_client(provider, temp_api_key, timeout=10, base_url=temp_base_url)
        else:
            client = self._providers.get_client(provider)
            if client is None:
                raise RuntimeError(f"There is no {provider.label} client")

            cached_models = self.get_cached_models(provider.value)
            if cached_models:
                logger.debug(f"Using cached models for {provider.value}")
                return cached_models

        all_models = [model.id for model in client.models.list().data]
        models = self.apply_filters(provider, all_models)
        logger.debug(f"{provider.label} models to choose from, {len(models)} of {len(all_models)}: {models}")

        self.cache_models_if_client_matches(provider.value, models, client)
        return models


__all__ = [
    "ModelManager",
]

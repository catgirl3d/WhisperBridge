"""
Model management for the API Manager package.

This module provides the ModelManager class for listing and filtering
available models from API providers, backed by an in-memory cache.
"""

import threading

from typing import Dict, List, Optional

from loguru import logger

from ..config import (
    filter_openai_model_selection,
    get_google_model_excludes,
    get_openai_model_excludes,
    openai_model_version,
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
        concurrent reinitialize() cannot interleave between them and let an
        outdated result poison the reset cache.

        Args:
            provider: Provider identifier (e.g., "openai", "google").
            models: List of model names to cache.
            client: The client instance that produced the result.
        """
        with self._cache_lock:
            if self._providers.get_client(provider) is client:
                self._models_cache[provider] = models

    def _is_excluded(self, model_id: str, exclude_terms: List[str]) -> bool:
        lowered = model_id.lower()
        return any(term in lowered for term in exclude_terms)

    def _sort_openai_models(self, model_ids: List[str]) -> List[str]:
        """The newest version first. Within a version: nano, mini, then the others by name."""
        def rank(model_id: str) -> tuple:
            major, minor = openai_model_version(model_id)
            size = 0 if "nano" in model_id else 1 if "mini" in model_id else 2
            return (-major, -minor, size, model_id)

        return sorted(model_ids, key=rank)

    def _sort_google_models(self, model_ids: List[str]) -> List[str]:
        def _rank_google(mid: str) -> tuple:
            lm = mid.lower()
            # Models with "-latest" should be at the end
            is_latest = 1 if "-latest" in lm else 0

            if "flash" in lm:
                base_rank = 0
            elif "pro" in lm:
                base_rank = 1
            else:
                base_rank = 2

            return (is_latest, base_rank, mid)

        return sorted(model_ids, key=_rank_google)

    def apply_filters(self, provider: APIProvider, model_ids: List[str]) -> List[str]:
        """The models that can be chosen in the settings, the preferred ones first."""
        if provider == APIProvider.OPENAI:
            exclude_terms = get_openai_model_excludes()
            return self._sort_openai_models(
                [m for m in filter_openai_model_selection(model_ids) if not self._is_excluded(m, exclude_terms)]
            )

        exclude_terms = get_google_model_excludes()
        return self._sort_google_models(
            [m for m in model_ids if m.lower().startswith("gemini-") and not self._is_excluded(m, exclude_terms)]
        )

    def get_available_models(self, provider: APIProvider, temp_api_key: Optional[str] = None) -> List[str]:
        """
        Get list of available models from API provider.

        Args:
            provider: The API provider to query.
            temp_api_key: If provided, use this key for a one-off request
                          instead of the configured client.

        Returns:
            The models to choose from.

        Raises:
            RuntimeError: If there is no client for the saved key.
            The error of the provider's library if the request fails.
        """
        if temp_api_key:
            logger.debug(f"Creating temporary client for {provider.value} using provided key.")
            client = create_client(provider, temp_api_key, timeout=10)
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

"""
API Manager orchestrator for WhisperBridge.

This module provides the APIManager class which coordinates all components
of the API management system.
"""

import threading
import time
from typing import Any, Dict, List, Optional

from loguru import logger
from tenacity import (
    retry,
    retry_if_exception,
    stop_after_attempt,
    wait_exponential,
)

from ..model_limits import get_model_max_completion_tokens
from ...services.config_service import ConfigService
from .errors import classify_error, is_retryable, requires_initialization
from .models import ModelManager
from .providers import ProviderRegistry
from ..provider_catalog import APIProvider


class APIManager:
    """
    Centralized API manager for handling authentication and requests.

    This class acts as a thin orchestrator that delegates to specialized
    components for provider management, caching, and model listing.
    """

    def __init__(self, config_service: ConfigService):
        """
        Initialize the APIManager.

        Args:
            config_service: The application's configuration service.
        """
        self.config_service = config_service
        self._lock = threading.RLock()
        self._is_initialized = False

        # Initialize components
        self._providers = ProviderRegistry(config_service)
        self._model_manager = ModelManager(self._providers)

    def initialize(self) -> bool:
        """
        Initialize API manager with configured providers.

        Returns:
            True if initialization succeeded, False otherwise.
        """
        with self._lock:
            success = False
            try:
                self._providers.initialize_all()
                success = True
            except Exception as e:
                logger.error(f"Failed to initialize API providers: {e}")

            # Always finalize to allow offline/partial functionality
            self._finalize_initialization()

        return success

    def reinitialize(self) -> bool:
        """
        Reinitialize API manager using the latest configuration values.

        Clears existing clients, then re-runs the standard initialization workflow
        so the manager picks up refreshed credentials or provider settings. Model
        cache is cleared to ensure fresh API calls with new credentials.

        Returns:
            True if reinitialization succeeded, False otherwise.
        """
        logger.info("Reinitializing API manager with updated settings")
        with self._lock:
            self._providers.clear()
            self._model_manager.clear_cached_models()
            self._is_initialized = False

        return self.initialize()

    def _finalize_initialization(self) -> None:
        """Finalize initialization with consistent status setting."""
        # Allow initialization even without API clients
        # The app can still run OCR and other features
        self._is_initialized = True

        if self._providers.has_any_clients():
            logger.info("API manager initialized successfully with clients")
        else:
            logger.info("API manager initialized (no API clients - translation features disabled)")

    def is_initialized(self) -> bool:
        """Check if API manager is initialized."""
        return self._is_initialized

    def has_current_provider(self) -> bool:
        """Check whether a client exists for the currently configured provider."""
        try:
            self._resolve_provider()
            return True
        except RuntimeError:
            return False

    def _resolve_provider(self, provider_name: Optional[str] = None) -> APIProvider:
        """
        Resolve and validate the configured API provider.

        Args:
            provider_name: Optional provider name override.

        Returns:
            The resolved APIProvider.

        Raises:
            RuntimeError: If provider is invalid or not available.
        """
        resolved_name = (provider_name or self.config_service.get_setting("api_provider") or "openai").strip().lower()
        try:
            selected_provider = APIProvider(resolved_name)
        except ValueError:
            raise RuntimeError(f"Invalid API provider '{resolved_name}' configured in settings.")

        if not self._providers.is_provider_available(selected_provider):
            raise RuntimeError(
                f"The configured API provider '{resolved_name}' is not available. "
                "Please check your API key in the settings."
            )

        return selected_provider

    @staticmethod
    def _resolve_model(model_hint: Optional[str], *, missing_message: str) -> str:
        """The model chosen in the settings. Raises ValueError with `missing_message` if there is none."""
        model = (model_hint or "").strip()
        if not model:
            raise ValueError(missing_message)
        return model

    def _build_llm_params(self, model: str, messages: List[Dict[str, Any]]) -> Dict[str, Any]:
        """Build common parameters for an LLM chat-completion request."""
        return {
            "model": model,
            "messages": messages,
            "max_completion_tokens": get_model_max_completion_tokens(model),
        }

    @requires_initialization
    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(),  # 1 s, then 2 s: the user is waiting
        retry=retry_if_exception(is_retryable),
        reraise=True,
    )
    def make_request_sync(self, provider: APIProvider, **kwargs) -> Any:
        """
        Make API request with retry logic.

        Args:
            provider: The API provider to use.
            **kwargs: Additional keyword arguments for the API request.

        Returns:
            The API response.

        Raises:
            ValueError: If provider is not configured.
            Exception: The provider's error, after the retries for the temporary ones.
        """
        if "temperature" in kwargs:
            raise TypeError("temperature is not a supported API request parameter")

        client = self._providers.get_client(provider)
        if not client:
            raise ValueError(f"Provider {provider.value} not configured. Please set up your API key in settings.")

        try:
            start_time = time.time()
            response = client.chat.completions.create(**kwargs)
            request_time = time.time() - start_time
            logger.debug(f"{provider.value} answered in {request_time:.2f}s, model={kwargs.get('model')}")
            return response

        except Exception as e:
            api_error = classify_error(e)
            logger.error(f"API request failed: {api_error.error_type.value} - {api_error.message}")
            raise

    @requires_initialization
    def make_translation_request(
        self,
        messages: List[Dict[str, Any]],
        model_hint: Optional[str] = None,
        **api_kwargs
    ) -> Any:
        """
        Makes a translation request using the configured provider.

        Args:
            messages: A list of messages for the chat completion.
            model_hint: The model name to use for the request. DeepL has no models.
            api_kwargs: target_lang and source_lang for DeepL.

        Returns:
            The API response.
        """
        selected_provider = self._resolve_provider()
        if selected_provider == APIProvider.DEEPL:
            return self.make_request_sync(selected_provider, messages=messages, **api_kwargs)

        model = self._resolve_model(
            model_hint, missing_message="No translation model is selected. Choose one in the settings."
        )
        api_params = self._build_llm_params(model, messages)

        # Reasoning effort is intentionally limited to text translation;
        # vision/OCR requests use make_vision_request and do not inherit it.
        if selected_provider == APIProvider.OPENAI:
            reasoning_effort = self.config_service.get_setting("openai_reasoning_effort") or "not_set"
            if reasoning_effort != "not_set":
                api_params["reasoning_effort"] = reasoning_effort

        return self.make_request_sync(selected_provider, **api_params)

    @requires_initialization
    def make_vision_request(self, messages: List[Dict[str, Any]], model_hint: str) -> Any:
        """
        Makes a vision request using the configured provider for multimodal content.

        This method handles vision-capable providers (OpenAI, Google) and normalizes
        responses to an OpenAI-like structure. For non-vision providers, raises an error.

        Args:
            messages: OpenAI-style message list with multimodal content.
            model_hint: Suggested model name (e.g., settings.openai_vision_model or settings.google_vision_model).

        Returns:
            The response, in the format OpenAI answers in.

        Raises:
            ValueError: If provider doesn't support vision or input validation fails.
        """
        # Select provider from settings
        selected_provider = self._resolve_provider()

        # Validate provider supports vision
        if selected_provider not in (APIProvider.OPENAI, APIProvider.GOOGLE):
            raise ValueError(f"{selected_provider.label} cannot read text in images. Choose another provider in the settings.")

        # Resolve final model
        final_model = self._resolve_model(
            model_hint, missing_message="No vision model is selected. Choose one in the settings."
        )

        # Validate input: require at least one image part for vision request
        has_image = False
        for msg in messages:
            if msg.get("role") == "user" and isinstance(msg.get("content"), list):
                for part in msg["content"]:
                    if isinstance(part, dict) and part.get("type") == "image_url":
                        has_image = True
                        break
            if has_image:
                break
        if not has_image:
            raise ValueError("Vision request requires an image part")

        # Build LLM params
        api_params = self._build_llm_params(final_model, messages)

        # Route to adapter (both providers now use the same path)
        return self.make_request_sync(selected_provider, **api_params)

    def extract_text_from_response(self, response: Any) -> str:
        """Text of the answer, "" if there is none. All providers answer in the OpenAI format."""
        return (response.choices[0].message.content or "") if response.choices else ""

    @requires_initialization
    def get_available_models_sync(self, provider: APIProvider, temp_api_key: Optional[str] = None) -> tuple[List[str], str]:
        """
        Get list of available models from API provider.

        Args:
            provider: The API provider to query.
            temp_api_key: If provided, use this key for a one-off request
                          instead of the configured client.

        Returns:
            Tuple of (models_list, source).
        """
        return self._model_manager.get_available_models(provider, temp_api_key)

    def shutdown(self) -> None:
        """Shutdown API manager and cleanup resources."""
        with self._lock:
            self._providers.clear()
            self._model_manager.clear_cached_models()
            self._is_initialized = False
            logger.info("API manager shutdown")


__all__ = [
    "APIManager",
]

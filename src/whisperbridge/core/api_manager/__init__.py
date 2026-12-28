"""
API Manager package for WhisperBridge.

Provides centralized API management with authentication,
error handling, and retry logic.
"""

import threading

from .manager import APIManager

# Singleton management
_api_manager: APIManager | None = None
_manager_lock = threading.RLock()


def get_api_manager() -> APIManager:
    """
    Get the global APIManager instance.

    This function ensures that a single instance of the APIManager is used throughout
    the application. It uses a lock to be thread-safe.
    """
    global _api_manager

    # Import config here to avoid circular imports
    from ...services.config_service import config_service

    with _manager_lock:
        if _api_manager is None:
            # Pass the global config_service instance to the APIManager
            _api_manager = APIManager(config_service)
        return _api_manager


__all__ = [
    "APIManager",
    "get_api_manager",
]

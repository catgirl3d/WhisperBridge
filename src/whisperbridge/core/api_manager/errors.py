"""
Error handling and diagnostics for the API Manager package.

This module contains:
- APIErrorType enum for categorizing errors
- APIError dataclass for error information
- requires_initialization decorator
- classify_error function for error classification
- is_retryable function for the retry decision
- log_network_diagnostics function for network debugging
"""

import importlib
import os
import platform
import sys
from dataclasses import dataclass
from enum import Enum
from functools import wraps
from typing import Any, Dict, Optional

import httpx
from loguru import logger


class APIErrorType(str, Enum):
    """Types of API errors."""

    AUTHENTICATION = "authentication"
    RATE_LIMIT = "rate_limit"
    QUOTA_EXCEEDED = "quota_exceeded"
    NETWORK = "network"
    TIMEOUT = "timeout"
    INVALID_REQUEST = "invalid_request"
    SERVER_ERROR = "server_error"
    UNKNOWN = "unknown"


@dataclass
class APIError:
    """API error information."""

    error_type: APIErrorType
    message: str


def requires_initialization(func):
    """Decorator to ensure API manager is initialized before method execution."""
    @wraps(func)
    def sync_wrapper(self, *args, **kwargs):
        if not self.is_initialized():
            raise RuntimeError("API manager not initialized")
        return func(self, *args, **kwargs)

    return sync_wrapper


def _http_status(error: Exception) -> Optional[int]:
    """The status is in a different place in the errors of OpenAI, Google and httpx (DeepL)."""
    response = getattr(error, "response", None)
    for status in (getattr(error, "status_code", None), getattr(error, "code", None), getattr(response, "status_code", None)):
        if isinstance(status, int):
            return status
    return None


def classify_error(error: Exception) -> APIError:
    """Recognize an error of any provider by its HTTP status, class name or text."""
    status = _http_status(error)
    name = type(error).__name__.lower()
    text = str(error).lower()

    def mentions(*words: str) -> bool:
        return any(word in text for word in words)

    if status == 401 or mentions("unauthorized", "invalid api key", "authentication"):
        error_type = APIErrorType.AUTHENTICATION
    elif mentions("rate limit", "too many requests"):
        error_type = APIErrorType.RATE_LIMIT
    elif status == 456 or mentions("quota", "billing"):  # 456 is DeepL's own status
        error_type = APIErrorType.QUOTA_EXCEEDED
    elif status == 429:
        error_type = APIErrorType.RATE_LIMIT
    elif "timeout" in name or mentions("timeout", "timed out"):
        error_type = APIErrorType.TIMEOUT
    elif isinstance(error, (httpx.NetworkError, httpx.RemoteProtocolError)) or mentions("network", "connection", "dns"):
        error_type = APIErrorType.NETWORK
    elif status is not None and status >= 500:
        error_type = APIErrorType.SERVER_ERROR
    elif mentions("invalid", "bad request", "malformed"):
        error_type = APIErrorType.INVALID_REQUEST
    else:
        error_type = APIErrorType.UNKNOWN
    return APIError(error_type, str(error) or type(error).__name__)


def is_retryable(error: Exception) -> bool:
    """Whether to repeat the request. Not after a timeout: the user has already waited long enough."""
    return classify_error(error).error_type in (
        APIErrorType.RATE_LIMIT,
        APIErrorType.NETWORK,
        APIErrorType.SERVER_ERROR,
    )


def log_network_diagnostics(url: Optional[str] = None, error: Optional[Exception] = None) -> None:
    """
    Log one-shot diagnostics to investigate crashes in frozen builds.

    Args:
        url: Optional URL that was being accessed.
        error: Optional error that occurred.
    """
    try:
        info: Dict[str, Any] = {
            "frozen": getattr(sys, "frozen", False),
            "meipass": getattr(sys, "_MEIPASS", None),
            "python": sys.version,
            "platform": platform.platform(),
            "executable": getattr(sys, "executable", None),
            "SSL_CERT_FILE": os.environ.get("SSL_CERT_FILE"),
            "REQUESTS_CA_BUNDLE": os.environ.get("REQUESTS_CA_BUNDLE"),
        }
        if url:
            info["url"] = url
        if error:
            info["error"] = str(error)

        # certifi
        try:
            import certifi  # type: ignore
            info["certifi.where"] = certifi.where()
            info["certifi.file"] = getattr(certifi, "__file__", None)
        except Exception as e:
            info["certifi.error"] = str(e)

        def _mod_info(name: str) -> Dict[str, Any]:
            try:
                m = importlib.import_module(name)
                return {
                    "file": getattr(m, "__file__", None),
                    "version": getattr(m, "__version__", None),
                }
            except Exception as ex:
                return {"error": str(ex)}

        # Critical runtime modules
        info["openai"] = _mod_info("openai")
        info["httpx"] = _mod_info("httpx")
        info["httpcore"] = _mod_info("httpcore")
        info["h11"] = _mod_info("h11")
        info["pydantic_core"] = _mod_info("pydantic_core")

        logger.debug(f"Network diagnostics: {info}")
    except Exception as e:
        logger.debug(f"Failed to log network diagnostics: {e}")


__all__ = [
    "APIErrorType",
    "APIError",
    "requires_initialization",
    "classify_error",
    "is_retryable",
    "log_network_diagnostics",
]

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
import openai
from loguru import logger


class APIErrorType(str, Enum):
    """Types of API errors."""

    RATE_LIMIT = "rate_limit"
    QUOTA_EXCEEDED = "quota_exceeded"
    NETWORK = "network"
    TIMEOUT = "timeout"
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


# OpenAI sends them with status 429, the same as for too many requests:
# https://developers.openai.com/api/docs/guides/error-codes
OPENAI_QUOTA_CODES = (
    "insufficient_quota",
    "credit_balance_exhausted",
    "organization_spend_limit_exceeded",
    "project_spend_limit_exceeded",
    "api_key_spend_limit_exceeded",
    "organization_usage_limit_exceeded",
)


def _error_type(error: Exception) -> APIErrorType:
    """Recognize an error by its class, HTTP status and code. The text is for people: its words and language change."""
    if isinstance(error, (openai.APITimeoutError, httpx.TimeoutException)):  # the first one is an APIConnectionError too
        return APIErrorType.TIMEOUT
    if isinstance(error, (openai.APIConnectionError, httpx.NetworkError, httpx.RemoteProtocolError)):
        return APIErrorType.NETWORK

    # The errors of OpenAI, Google and httpx (DeepL) all keep the HTTP response
    status = getattr(getattr(error, "response", None), "status_code", None)
    if status is None:
        return APIErrorType.UNKNOWN
    if status in (402, 456):  # Google, DeepL
        return APIErrorType.QUOTA_EXCEEDED
    if status == 429:
        codes = (getattr(error, "code", None), getattr(error, "type", None))
        return APIErrorType.QUOTA_EXCEEDED if any(code in OPENAI_QUOTA_CODES for code in codes) else APIErrorType.RATE_LIMIT
    if status in (408, 504):
        return APIErrorType.TIMEOUT
    if status >= 500:
        return APIErrorType.SERVER_ERROR
    return APIErrorType.UNKNOWN


def classify_error(error: Exception) -> APIError:
    return APIError(_error_type(error), str(error) or type(error).__name__)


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

"""
Error handling for the API Manager package.

This module contains:
- APIErrorType enum for categorizing errors
- APIError dataclass for error information
- requires_initialization decorator
- IncompleteAnswer exception for an answer the model did not finish
- classify_error function for error classification
- is_retryable function for the retry decision
"""

from dataclasses import dataclass
from enum import Enum
from functools import wraps

import httpx
import openai


class APIErrorType(str, Enum):
    """Types of API errors, named as the user sees them."""

    RATE_LIMIT = "Rate limit exceeded"
    QUOTA_EXCEEDED = "Quota exceeded"
    NETWORK = "Network error"
    TIMEOUT = "Request timed out"
    SERVER_ERROR = "Server error"
    CUT_OFF = "Answer cut off"
    UNKNOWN = "Failed"


@dataclass
class APIError:
    """API error information."""

    error_type: APIErrorType
    message: str


class IncompleteAnswer(Exception):
    """The model stopped before the end of its answer. `text` is what it had written by then."""

    def __init__(self, text: str, reason: str):
        super().__init__(f"The model stopped before the end of its answer: {reason}")
        self.text = text
        self.reason = reason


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

    if isinstance(error, IncompleteAnswer) and error.reason == "length":  # any other reason has to be explained
        return APIErrorType.CUT_OFF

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


def _provider_message(response) -> str:
    """The provider's own words: OpenAI and Google send {"error": {"message": ...}}, DeepL usually {"message": ...}."""
    try:
        body = response.json()
        return str(body.get("error", body)["message"] or "")
    except (ValueError, AttributeError, KeyError, TypeError):  # not from the provider, e.g. the web page of a proxy
        return ""


def _error_message(error: Exception) -> str:
    response = getattr(error, "response", None)
    if response is not None:
        return _provider_message(response) or f"HTTP {response.status_code} {response.reason_phrase}".strip()
    if isinstance(error, openai.APIConnectionError) and error.__cause__:
        error = error.__cause__  # the error itself says only "Connection error."
    return str(error) or type(error).__name__


def classify_error(error: Exception) -> APIError:
    return APIError(_error_type(error), _error_message(error))


def is_retryable(error: Exception) -> bool:
    """Whether to repeat the request. Not after a timeout: the user has already waited long enough."""
    return classify_error(error).error_type in (
        APIErrorType.RATE_LIMIT,
        APIErrorType.NETWORK,
        APIErrorType.SERVER_ERROR,
    )


__all__ = [
    "APIErrorType",
    "APIError",
    "IncompleteAnswer",
    "requires_initialization",
    "classify_error",
    "is_retryable",
]

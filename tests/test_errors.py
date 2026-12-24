"""
Tests for error handling in api_manager.errors module.

This module tests error classification functionality including:
- Timeout and network errors, recognized by their class
- Proxy and text-only errors, which are unknown and not retried
- OpenAI quota errors, told apart from rate limits by their code
- Words of the provider, or the HTTP status if it sent none
- Error without a text named by its class
- requires_initialization decorator
"""

import httpx
import openai
import pytest

from whisperbridge.core.api_manager.errors import (
    APIError,
    APIErrorType,
    IncompleteAnswer,
    classify_error,
    is_retryable,
    requires_initialization,
)


REQUEST = httpx.Request("POST", "https://api.example.test/")


# Errors with a status are tested in test_translation_service.py, as the real libraries raise them
ERRORS_WITHOUT_A_STATUS = [
    pytest.param(openai.APITimeoutError(request=REQUEST), APIErrorType.TIMEOUT, False, id="openai-timeout"),
    pytest.param(httpx.ConnectTimeout("no words"), APIErrorType.TIMEOUT, False, id="httpx-connect-timeout"),
    pytest.param(httpx.ReadTimeout("no words"), APIErrorType.TIMEOUT, False, id="httpx-read-timeout"),
    pytest.param(openai.APIConnectionError(message="no words", request=REQUEST), APIErrorType.NETWORK, True,
                 id="openai-connection"),
    pytest.param(httpx.ConnectError("no words"), APIErrorType.NETWORK, True, id="httpx-connect"),
    pytest.param(httpx.ReadError("no words"), APIErrorType.NETWORK, True, id="httpx-read"),
    pytest.param(httpx.RemoteProtocolError("no words"), APIErrorType.NETWORK, True, id="httpx-disconnected"),
    # Not "Network error": the user has to see what the proxy wants
    pytest.param(httpx.ProxyError("407 Proxy Authentication Required"), APIErrorType.UNKNOWN, False, id="httpx-proxy"),
    pytest.param(ValueError("network connection timeout, billing quota, rate limit"), APIErrorType.UNKNOWN, False,
                 id="only-words"),
]


@pytest.mark.parametrize(("error", "error_type", "retryable"), ERRORS_WITHOUT_A_STATUS)
def test_error_without_a_status_is_recognized_by_its_class(error, error_type, retryable):
    assert classify_error(error) == APIError(error_type, str(error))
    assert is_retryable(error) is retryable


@pytest.mark.parametrize("field", ["code", "type"])
@pytest.mark.parametrize("value", [
    "insufficient_quota",
    "credit_balance_exhausted",
    "organization_spend_limit_exceeded",
    "project_spend_limit_exceeded",
    "api_key_spend_limit_exceeded",
    "organization_usage_limit_exceeded",
])
def test_openai_quota_is_not_a_rate_limit(field, value):
    """Both come with status 429, only the code tells them apart."""
    error = openai.RateLimitError("no words", response=httpx.Response(429, request=REQUEST), body={field: value})

    assert classify_error(error).error_type == APIErrorType.QUOTA_EXCEEDED
    assert not is_retryable(error)


def test_error_without_a_text_is_named_by_its_class():
    assert classify_error(httpx.ReadError("")).message == "ReadError"


def http_error(status, **reply):
    return httpx.HTTPStatusError("no words", request=REQUEST, response=httpx.Response(status, request=REQUEST, **reply))


@pytest.mark.parametrize("body", [
    pytest.param({"error": {"message": "No such model"}}, id="openai-google"),
    pytest.param({"message": "No such model"}, id="deepl"),
])
def test_message_is_what_the_provider_said(body):
    assert classify_error(http_error(400, json=body)).message == "No such model"


@pytest.mark.parametrize("reply", [
    pytest.param({"text": ""}, id="empty"),
    pytest.param({"text": "<html><body>Blocked</body></html>"}, id="web-page"),
    pytest.param({"content": "<html>Доступ закрыт</html>".encode("cp1251")}, id="web-page-cp1251"),
    pytest.param({"json": {}}, id="no-message"),
    pytest.param({"json": {"message": None}}, id="null-message"),
    pytest.param({"json": {"error": "denied"}}, id="error-is-a-word"),
    pytest.param({"json": ["denied"]}, id="list"),
])
def test_reply_without_words_is_named_by_its_status(reply):
    assert classify_error(http_error(403, **reply)).message == "HTTP 403 Forbidden"


def test_status_may_have_no_name():
    assert classify_error(http_error(456, text="")).message == "HTTP 456"


class TestRequiresInitializationDecorator:
    """Tests for requires_initialization decorator."""

    def test_requires_initialization_decorator_blocks_uninitialized(self):
        """Test that decorator blocks calls when not initialized."""
        # Arrange
        class TestClass:
            def __init__(self):
                self._initialized = False

            @requires_initialization
            def test_method(self):
                return "success"

            def is_initialized(self):
                return self._initialized

        obj = TestClass()

        # Act & Assert
        with pytest.raises(RuntimeError, match="API manager not initialized"):
            obj.test_method()

    def test_requires_initialization_decorator_allows_initialized(self):
        """Test that decorator allows calls after initialization."""
        # Arrange
        class TestClass:
            def __init__(self):
                self._initialized = False

            @requires_initialization
            def test_method(self):
                return "success"

            def is_initialized(self):
                return self._initialized

        obj = TestClass()
        obj._initialized = True

        # Act
        result = obj.test_method()

        # Assert
        assert result == "success"


@pytest.mark.parametrize("reason, error_type", [("length", APIErrorType.CUT_OFF), ("content_filter", APIErrorType.UNKNOWN)])
def test_incomplete_answer(reason, error_type):
    error = IncompleteAnswer("half", reason)

    assert classify_error(error) == APIError(error_type, f"The model stopped before the end of its answer: {reason}")
    assert "half" not in classify_error(error).message
    assert not is_retryable(error)

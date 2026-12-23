"""
Tests for error handling in api_manager.errors module.

This module tests error classification functionality including:
- Timeout and network errors, recognized by their class
- Proxy and text-only errors, which are unknown and not retried
- OpenAI quota errors, told apart from rate limits by their code
- Error without a text named by its class
- requires_initialization decorator
- Network diagnostics logging
"""

import sys

import httpx
import openai
import pytest

from whisperbridge.core.api_manager.errors import (
    APIError,
    APIErrorType,
    classify_error,
    is_retryable,
    log_network_diagnostics,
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


class TestNetworkDiagnostics:
    """Tests for log_network_diagnostics function."""

    def test_log_network_diagnostics_includes_runtime_context(self, mocker, loguru_caplog):
        """Test that diagnostics log contains the runtime context needed for debugging."""
        # Arrange
        fake_certifi = mocker.Mock()
        fake_certifi.where.return_value = "/fake/cacert.pem"
        fake_certifi.__file__ = "/fake/certifi.py"

        module_map = {
            "openai": mocker.Mock(__file__="/pkg/openai.py", __version__="1.0.0"),
            "httpx": mocker.Mock(__file__="/pkg/httpx.py", __version__="2.0.0"),
            "httpcore": mocker.Mock(__file__="/pkg/httpcore.py", __version__="3.0.0"),
            "h11": mocker.Mock(__file__="/pkg/h11.py", __version__="4.0.0"),
            "pydantic_core": mocker.Mock(__file__="/pkg/pydantic_core.py", __version__="5.0.0"),
        }

        mocker.patch("sys.frozen", False, create=True)
        mocker.patch("platform.platform", return_value="Windows-11")
        mocker.patch("sys.executable", "/path/to/python.exe")
        mocker.patch("sys.version", "3.12.0")
        mocker.patch.dict(sys.modules, {"certifi": fake_certifi})
        mocker.patch.dict(
            "os.environ",
            {
                "SSL_CERT_FILE": "/env/ssl.pem",
                "REQUESTS_CA_BUNDLE": "/env/requests.pem",
            },
            clear=False,
        )
        mocker.patch(
            "whisperbridge.core.api_manager.errors.importlib.import_module",
            side_effect=lambda name: module_map[name],
        )

        # Act
        log_network_diagnostics(
            url="https://api.example.com",
            error=RuntimeError("boom"),
        )

        # Assert
        network_logs = [
            record.message for record in loguru_caplog.records
            if "Network diagnostics:" in record.message
        ]
        assert len(network_logs) == 1

        message = network_logs[0]
        assert "'frozen': False" in message
        assert "'python': '3.12.0'" in message
        assert "'platform': 'Windows-11'" in message
        assert "'executable': '/path/to/python.exe'" in message
        assert "'SSL_CERT_FILE': '/env/ssl.pem'" in message
        assert "'REQUESTS_CA_BUNDLE': '/env/requests.pem'" in message
        assert "'url': 'https://api.example.com'" in message
        assert "'error': 'boom'" in message
        assert "'certifi.where': '/fake/cacert.pem'" in message
        assert "'openai': {'file': '/pkg/openai.py', 'version': '1.0.0'}" in message
        assert "'pydantic_core': {'file': '/pkg/pydantic_core.py', 'version': '5.0.0'}" in message

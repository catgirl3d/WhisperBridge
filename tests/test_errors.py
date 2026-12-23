"""
Tests for error handling in api_manager.errors module.

This module tests error classification functionality including:
- Authentication error classification
- Rate limit error classification
- Network/timeout error classification
- Server error classification (5xx)
- Unknown error fallback
- requires_initialization decorator
- Network diagnostics logging
"""

import sys

import httpx
import openai
import pytest
from google.genai import errors as google_errors

from whisperbridge.core.api_manager.errors import (
    APIErrorType,
    classify_error,
    is_retryable,
    log_network_diagnostics,
    requires_initialization,
)


REQUEST = httpx.Request("POST", "https://api.example.test/")


def openai_error(error_class, status, message):
    return error_class(message, response=httpx.Response(status, request=REQUEST), body=None)


def google_error(status, message):
    return google_errors.APIError(status, {"error": {"code": status, "message": message, "status": "X"}})


def deepl_error(status):
    return httpx.HTTPStatusError(f"Client error '{status}'", request=REQUEST, response=httpx.Response(status, request=REQUEST))


PROVIDER_ERRORS = [
    pytest.param(openai_error(openai.AuthenticationError, 401, "Incorrect API key provided"),
                 APIErrorType.AUTHENTICATION, False, id="openai-auth"),
    pytest.param(openai_error(openai.RateLimitError, 429, "Rate limit reached. Add a payment method at .../account/billing"),
                 APIErrorType.RATE_LIMIT, True, id="openai-rate-limit"),
    pytest.param(openai_error(openai.RateLimitError, 429, "You exceeded your current quota"),
                 APIErrorType.QUOTA_EXCEEDED, False, id="openai-quota"),
    pytest.param(openai.APITimeoutError(request=REQUEST), APIErrorType.TIMEOUT, False, id="openai-timeout"),
    pytest.param(openai.APIConnectionError(request=REQUEST), APIErrorType.NETWORK, True, id="openai-connection"),
    pytest.param(openai_error(openai.InternalServerError, 503, "Overloaded"),
                 APIErrorType.SERVER_ERROR, True, id="openai-503"),
    pytest.param(openai_error(openai.BadRequestError, 400, "Unsupported value"),
                 APIErrorType.UNKNOWN, False, id="openai-400"),
    pytest.param(google_error(429, "Resource has been exhausted"), APIErrorType.RATE_LIMIT, True, id="google-429"),
    pytest.param(google_error(503, "The model is overloaded"), APIErrorType.SERVER_ERROR, True, id="google-503"),
    pytest.param(google_error(400, "API key not valid. INVALID_ARGUMENT"),
                 APIErrorType.INVALID_REQUEST, False, id="google-400"),
    pytest.param(deepl_error(456), APIErrorType.QUOTA_EXCEEDED, False, id="deepl-456"),
    pytest.param(deepl_error(429), APIErrorType.RATE_LIMIT, True, id="deepl-429"),
    pytest.param(deepl_error(503), APIErrorType.SERVER_ERROR, True, id="deepl-503"),
    pytest.param(httpx.ConnectError("[Errno 11001] getaddrinfo failed"), APIErrorType.NETWORK, True, id="httpx-connect"),
    # Windows describes the error in its own language, so the text does not help
    pytest.param(httpx.ReadError("[WinError 10054] Удаленный хост принудительно разорвал существующее подключение"),
                 APIErrorType.NETWORK, True, id="httpx-read"),
    pytest.param(httpx.RemoteProtocolError("Server disconnected without sending a response."),
                 APIErrorType.NETWORK, True, id="httpx-disconnected"),
    # Not "Network error": the user has to see what the proxy wants
    pytest.param(httpx.ProxyError("407 Proxy Authentication Required"), APIErrorType.AUTHENTICATION, False, id="httpx-proxy"),
    pytest.param(httpx.ReadTimeout("The read operation timed out"), APIErrorType.TIMEOUT, False, id="httpx-read-timeout"),
    pytest.param(ValueError("Model name must be provided"), APIErrorType.UNKNOWN, False, id="value-error"),
]


@pytest.mark.parametrize(("error", "error_type", "retryable"), PROVIDER_ERRORS)
def test_classify_error_recognizes_provider_errors(error, error_type, retryable):
    """Each provider's error is recognized by its status, class name or text."""
    api_error = classify_error(error)

    assert api_error.error_type == error_type
    assert api_error.message == str(error)
    assert is_retryable(error) is retryable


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

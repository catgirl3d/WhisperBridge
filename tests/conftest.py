"""
Pytest configuration for WhisperBridge test suite.

This file provides common fixtures for all tests.
Note: Python path is configured via pyproject.toml's pythonpath setting.
"""

import functools
import json
import logging
import os
import socket
import ssl
import tempfile
from pathlib import Path
from types import SimpleNamespace
from weakref import WeakSet

import httpx
import keyring
import pytest
from keyring.backends import null
from keyring.errors import PasswordDeleteError
from loguru import logger

from whisperbridge.core import config

# Windows of the tests must not appear on the desktop, where they take the focus and get what the developer is typing
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

# Code running between tests (e.g. a timer of a closing window) must not reach the real profile either, so defaults are set for the whole process.
keyring.set_keyring(null.Keyring())
_shared_ssl_context = functools.cache(ssl.create_default_context)
_profile_dir = tempfile.TemporaryDirectory(prefix="whisperbridge-tests-")
config.get_config_path = lambda: Path(_profile_dir.name)

# The network is closed as well. The hosts are collected: the app handles a failed connection, so the test would still pass.
_requested_hosts = []


def _refuse_connection(host, *args, **kwargs):
    _requested_hosts.append(host)
    raise OSError(f"Tests must not use the network: {host}")


socket.getaddrinfo = _refuse_connection


@pytest.fixture(autouse=True)
def closed_network():
    """Fail a test that tried to reach the network. Local addresses are no exception: a proxy may be listening there."""
    yield
    hosts = _requested_hosts.copy()
    _requested_hosts.clear()
    assert not hosts, f"This test or a thread of an earlier one tried to connect to {hosts}"


@pytest.fixture(autouse=True)
def isolated_user_data(tmp_path, monkeypatch):
    """Keep every test away from the developer's real settings.json and stored API keys.

    Returns the in-memory key store as a {key_name: value} dict.
    """
    from whisperbridge.services.config_service import config_service

    stored_keys = {}

    def delete_password(service, name):
        if name not in stored_keys:
            raise PasswordDeleteError(service)
        del stored_keys[name]

    monkeypatch.setattr(keyring, "get_password", lambda service, name: stored_keys.get(name))
    monkeypatch.setattr(keyring, "set_password", lambda service, name, value: stored_keys.__setitem__(name, value))
    monkeypatch.setattr(keyring, "delete_password", delete_password)
    monkeypatch.setattr("whisperbridge.core.config.get_config_path", lambda: tmp_path / ".whisperbridge")
    monkeypatch.setattr(config_service, "_settings", None)
    monkeypatch.setattr(config_service, "_observers", WeakSet())  # windows and apps left over by earlier tests
    return stored_keys


@pytest.fixture(scope="session")
def qapp():
    """Create QApplication instance for Qt tests."""
    try:
        from PySide6.QtWidgets import QApplication
        app = QApplication.instance()
        if app is None:
            app = QApplication([])
        yield app
    except ImportError:
        # Qt not available - skip fixture
        pytest.skip("PySide6 not available")


@pytest.fixture
def ui(qtbot, mocker):
    """Real UIService and windows; only the tray icon, notifications and the owning app are stubs."""
    from whisperbridge.services import ui_service

    mocker.patch.object(ui_service, "TrayManager")
    notifier = mocker.patch.object(ui_service, "get_notification_service").return_value
    service = ui_service.UIService(app=mocker.Mock())
    service.notifier = notifier
    qtbot.addWidget(service.selection_overlay)
    yield service
    for window in [*service.overlay_windows.values(), service.reader_window]:
        if window:
            window.dismiss()
            window.deleteLater()
    if service.settings_dialog:
        service.settings_dialog.close()
        service.settings_dialog.deleteLater()


@pytest.fixture
def loguru_caplog(caplog):
    """Fixture to bridge loguru to pytest caplog with proper cleanup."""
    # Remove all handlers to avoid duplicate logs or side effects
    logger.remove()
    
    # Add caplog handler
    handler_id = logger.add(caplog.handler, format="{message}")
    caplog.set_level(logging.DEBUG)
    
    yield caplog
    
    # Cleanup: remove caplog handler
    try:
        logger.remove(handler_id)
    except ValueError:
        # Handler already removed
        pass


@pytest.fixture
def provider(monkeypatch):
    """Fake network under the real app: what the provider replies, and what was sent to it.

    `answer` is the content of the reply, `has_choices` whether the reply has choices at all, `status` its HTTP status,
    `error` what an unsuccessful reply says, `finish_reason` why the model stopped, in the words of the provider;
    None is a normal end; `detected_language` the source language DeepL reports in its reply.
    """
    from whisperbridge.core import api_manager as api_manager_module
    from whisperbridge.services import translation_service as translation_module
    from whisperbridge.services.config_service import config_service

    fake = SimpleNamespace(answer="giraffe text", has_choices=True, status=200, error={"message": "rejected"}, finish_reason=None,
                           detected_language=None, requests=[])

    def handle(_transport, request):
        fake.requests.append(SimpleNamespace(url=str(request.url), body=request.read().decode()))
        if fake.status != 200:
            body = fake.error if "deepl" in request.url.host else {"error": fake.error}
            return httpx.Response(fake.status, json=body, request=request)
        if "deepl" in request.url.host:
            translation = {"text": fake.answer, "detected_source_language": fake.detected_language}
            return httpx.Response(200, json={"translations": [translation]}, request=request)
        if "googleapis" in request.url.host:
            content = {"parts": [{"text": fake.answer}], "role": "model"}
            candidates = [{"content": content, "finishReason": fake.finish_reason or "STOP"}] if fake.has_choices else []
            return httpx.Response(200, json={"candidates": candidates}, request=request)
        message = {"role": "assistant", "content": fake.answer}
        choices = [{"index": 0, "finish_reason": fake.finish_reason or "stop", "message": message}]
        body = {"id": "1", "object": "chat.completion", "created": 0, "model": "m",
                "choices": choices if fake.has_choices else []}
        return httpx.Response(200, content=json.dumps(body), headers={"content-type": "application/json"}, request=request)

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", handle)
    monkeypatch.setattr(ssl, "create_default_context", _shared_ssl_context)  # 0.5 s for every new client
    monkeypatch.setattr(api_manager_module, "_api_manager", None)
    monkeypatch.setattr(translation_module, "_translation_service", None)
    # No Google key: a test that needs it sets one
    config_service.update_settings({
        "api_provider": "openai",
        "openai_api_key": "sk-" + "a" * 48,
        "deepl_api_key": "12345678-1234-1234-1234-123456789012:fx",
    })
    return fake


# ============================================================================
# Shared API Manager & Config Fixtures
# ============================================================================

@pytest.fixture
def mock_config_service(mocker):
    """Create a mock config service for testing."""
    config = mocker.Mock()
    config.get_setting = mocker.Mock(return_value=None)
    return config


@pytest.fixture
def api_manager(mock_config_service):
    """Create an APIManager instance for testing."""
    from whisperbridge.core.api_manager.manager import APIManager
    return APIManager(mock_config_service)


@pytest.fixture
def mock_openai_response(mocker):
    """Create a standard OpenAI API response mock."""
    mock_response = mocker.Mock()
    mock_response.choices = [mocker.Mock()]
    mock_response.choices[0].message.content = "Test response"
    mock_response.choices[0].finish_reason = "stop"
    return mock_response


@pytest.fixture
def mock_deepl_response(mocker):
    """Create a standard DeepL API response mock."""
    mock_response = mocker.Mock()
    mock_response.choices = [mocker.Mock()]
    mock_response.choices[0].message.content = "Translated text"
    mock_response.choices[0].finish_reason = "stop"
    return mock_response


@pytest.fixture
def mock_openai_client(mocker, mock_openai_response):
    """Mock OpenAI client with standard response."""
    mock_client = mocker.Mock()
    mock_client.chat.completions.create.return_value = mock_openai_response
    
    mocker.patch(
        "whisperbridge.core.api_manager.providers.openai.OpenAI",
        return_value=mock_client
    )
    return mock_client


@pytest.fixture
def mock_google_client(mocker, mock_openai_response):
    """Mock Google client with standard response."""
    mock_client = mocker.Mock()
    mock_client.chat.completions.create.return_value = mock_openai_response
    
    mocker.patch(
        "whisperbridge.core.api_manager.providers.GoogleChatClientAdapter",
        return_value=mock_client
    )
    return mock_client


@pytest.fixture
def mock_deepl_client(mocker, mock_deepl_response):
    """Mock DeepL client with standard response.
    
    Returns an object with:
        - client: The mock client
        - patch: The patch object for verifying initialization parameters
    """
    mock_client = mocker.Mock()
    mock_client.chat.completions.create.return_value = mock_deepl_response
    
    deepl_patch = mocker.patch(
        "whisperbridge.core.api_manager.providers.DeepLClientAdapter",
        return_value=mock_client
    )
    
    class MockDeepLClient:
        def __init__(self, client, patch):
            self.client = client
            self.patch = patch
    
    return MockDeepLClient(mock_client, deepl_patch)


# ============================================================================
# Provider Configuration Fixtures
# ============================================================================

@pytest.fixture
def config_openai(mock_config_service):
    """Configure mock config service for OpenAI provider."""
    mock_config_service.get_setting.side_effect = lambda key: {
        "openai_api_key": "sk-test123",
        "api_provider": "openai",
        "api_timeout": 30,
    }.get(key)
    return mock_config_service


@pytest.fixture
def config_google(mock_config_service):
    """Configure mock config service for Google provider."""
    mock_config_service.get_setting.side_effect = lambda key: {
        "google_api_key": "AIzatest123",
        "api_provider": "google",
        "api_timeout": 30,
    }.get(key)
    return mock_config_service


@pytest.fixture
def config_deepl(mock_config_service):
    """Configure mock config service for DeepL provider."""
    mock_config_service.get_setting.side_effect = lambda key: {
        "deepl_api_key": "12345678-1234-1234-1234-123456789012:fx",
        "deepl_plan": "pro",
        "api_provider": "deepl",
        "api_timeout": 30,
    }.get(key)
    return mock_config_service

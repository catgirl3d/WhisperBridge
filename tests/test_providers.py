"""
Tests for ProviderRegistry class in api_manager.providers module.

A client is created on first use, once, with the key that is in the settings at that moment.
"""

import threading
from types import SimpleNamespace

import httpx
import openai
import pytest

from whisperbridge.core.api_manager.providers import ProviderRegistry, create_client
from whisperbridge.core.provider_catalog import APIProvider
from whisperbridge.services.config_service import config_service


KEYS = {
    APIProvider.OPENAI: "sk-" + "a" * 48,
    APIProvider.GOOGLE: "AQ." + "a" * 50,
    APIProvider.DEEPL: "12345678-1234-1234-1234-123456789012:fx",
    APIProvider.CUSTOM: "my custom key",
}


@pytest.mark.parametrize("provider", APIProvider)
def test_client_uses_the_key_and_the_timeout_from_the_settings(mocker, provider):
    """The clients are real; only the HTTP transport is fake."""
    settings = {f"{provider.value}_api_key": KEYS[provider], "api_timeout": 17}
    if provider == APIProvider.CUSTOM:
        settings["custom_base_url"] = "https://custom.example.test/v1"
    config_service.update_settings(settings)
    send = mocker.patch.object(httpx.HTTPTransport, "handle_request", autospec=True, side_effect=httpx.ConnectTimeout("stop"))
    registry = ProviderRegistry(config_service)
    model = {} if provider == APIProvider.DEEPL else {"model": "m"}

    with pytest.raises((openai.APITimeoutError, httpx.ConnectTimeout)):
        registry.get_client(provider).chat.completions.create(messages=[{"role": "user", "content": "hi"}], **model)

    [call] = send.call_args_list
    request = call.args[1]
    assert any(KEYS[provider] in value for value in request.headers.values())
    assert request.extensions["timeout"]["read"] == 17


def test_custom_client_sends_requests_to_the_base_url_without_the_chat_endpoint(mocker):
    openai_class = mocker.patch("whisperbridge.core.api_manager.providers.openai.OpenAI")

    create_client(
        APIProvider.CUSTOM, "key", timeout=10, base_url="https://api.example.test/v1/chat/completions/"
    )

    assert openai_class.call_args.kwargs["base_url"] == "https://api.example.test/v1"


def test_custom_client_without_a_base_url_is_not_created_for_openai():
    with pytest.raises(ValueError, match="no Base URL"):
        create_client(APIProvider.CUSTOM, "key", timeout=10, base_url=None)


def test_custom_provider_takes_any_key_and_the_base_url_from_the_settings(mocker):
    create_client = mocker.patch("whisperbridge.core.api_manager.providers.create_client")
    config_service.update_settings({"custom_api_key": "any text", "custom_base_url": "https://api.example.test/v1"})
    registry = ProviderRegistry(config_service)

    assert registry.has_key(APIProvider.CUSTOM)
    registry.get_client(APIProvider.CUSTOM)

    assert create_client.call_args.args == (APIProvider.CUSTOM, "any text")
    assert create_client.call_args.kwargs["base_url"] == "https://api.example.test/v1"


def test_client_is_created_on_first_use_and_only_for_the_asked_provider(mocker):
    create_client = mocker.patch(
        "whisperbridge.core.api_manager.providers.create_client", side_effect=lambda *args, **kwargs: object()
    )
    config_service.update_settings({f"{provider.value}_api_key": key for provider, key in KEYS.items()})
    registry = ProviderRegistry(config_service)

    assert registry.has_key(APIProvider.OPENAI)
    assert not registry.is_current(object())
    create_client.assert_not_called()

    client = registry.get_client(APIProvider.OPENAI)

    assert registry.get_client(APIProvider.OPENAI) is client
    assert registry.is_current(client)
    assert [call.args[0] for call in create_client.call_args_list] == [APIProvider.OPENAI]


def test_requests_that_come_at_once_share_one_client(mocker):
    calls = []
    second_creation = threading.Event()

    def create(*args, **kwargs):
        calls.append(args)
        if len(calls) > 1:
            second_creation.set()
        second_creation.wait(0.2)  # gives the other threads the time to start a creation of their own
        return object()

    mocker.patch("whisperbridge.core.api_manager.providers.create_client", side_effect=create)
    config_service.update_settings({"openai_api_key": KEYS[APIProvider.OPENAI]})
    registry = ProviderRegistry(config_service)
    barrier = threading.Barrier(5)
    clients = []

    def ask():
        barrier.wait(2)
        clients.append(registry.get_client(APIProvider.OPENAI))

    threads = [threading.Thread(target=ask) for _ in range(5)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(5)

    assert len(calls) == 1
    assert len(clients) == 5 and all(client is clients[0] for client in clients)


def test_key_changed_while_a_client_is_being_created(mocker):
    """Saving the settings does not wait for the creation, and the client of the old key is not kept."""
    old_key, new_key = "sk-" + "a" * 48, "sk-" + "b" * 48
    entered, release = threading.Event(), threading.Event()

    def create(provider, api_key, **kwargs):
        if api_key == old_key:
            entered.set()
            release.wait(5)
        return SimpleNamespace(key=api_key)

    mocker.patch("whisperbridge.core.api_manager.providers.create_client", side_effect=create)
    config_service.update_settings({"openai_api_key": old_key})
    registry = ProviderRegistry(config_service)
    thread = threading.Thread(target=registry.get_client, args=(APIProvider.OPENAI,))
    thread.start()
    try:
        assert entered.wait(2)

        config_service.update_settings({"openai_api_key": new_key})
        registry.clear()

        assert thread.is_alive()  # clear() returned although the creation is still blocked
    finally:
        release.set()
        thread.join(5)

    assert registry.get_client(APIProvider.OPENAI).key == new_key


def test_client_that_cannot_be_created_is_tried_again_and_does_not_stop_the_others(mocker):
    config_service.update_settings({
        "openai_api_key": KEYS[APIProvider.OPENAI],
        "deepl_api_key": KEYS[APIProvider.DEEPL],
    })
    client = object()
    mocker.patch(
        "whisperbridge.core.api_manager.providers.openai.OpenAI", side_effect=[RuntimeError("no certificates"), client]
    )
    registry = ProviderRegistry(config_service)

    with pytest.raises(RuntimeError, match="no certificates"):
        registry.get_client(APIProvider.OPENAI)

    assert registry.get_client(APIProvider.DEEPL) is not None
    assert registry.get_client(APIProvider.OPENAI) is client


KEY_LOOKS = {
    APIProvider.OPENAI: ["sk-" + "a" * 48, "sk-proj-" + "a" * 156, "sk-svcacct-" + "a" * 156],
    APIProvider.GOOGLE: ["AQ." + "a" * 50, "AIza" + "a" * 35],
    APIProvider.DEEPL: ["12345678-1234-1234-1234-123456789abc", "12345678-1234-1234-1234-123456789abc:fx"],
}


@pytest.mark.parametrize("owner, key", [(owner, key) for owner, keys in KEY_LOOKS.items() for key in keys])
def test_key_in_all_fields_is_used_only_by_its_own_provider(mocker, owner, key):
    create_client = mocker.patch("whisperbridge.core.api_manager.providers.create_client")
    config_service.update_settings({f"{provider.value}_api_key": key for provider in APIProvider})
    registry = ProviderRegistry(config_service)

    for provider in APIProvider:
        if provider == APIProvider.CUSTOM:
            continue  # any text can be a key of a custom endpoint
        registry.get_client(provider)

    assert [call.args for call in create_client.call_args_list] == [(owner, key)]


@pytest.mark.parametrize("key", ["AQx" + "a" * 50, "my sk-key", "12345678-1234", "a" * 40])
def test_text_that_is_no_key_is_used_by_nobody(mocker, key):
    create_client = mocker.patch("whisperbridge.core.api_manager.providers.create_client")
    config_service.update_settings({f"{provider.value}_api_key": key for provider in APIProvider})
    registry = ProviderRegistry(config_service)

    for provider in APIProvider:
        if provider == APIProvider.CUSTOM:
            continue  # any text is the key of a custom endpoint
        assert not registry.has_key(provider)
        assert registry.get_client(provider) is None

    create_client.assert_not_called()

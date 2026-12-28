"""Hermetic unit tests for the DeepL client adapter.

The client is real; only the HTTP transport is fake.
"""

import ssl
import urllib.request
from types import SimpleNamespace
from urllib.parse import parse_qs

import httpcore
import httpx
import pytest

from whisperbridge.providers import deepl_adapter
from whisperbridge.providers.deepl_adapter import DeepLClientAdapter

MESSAGES = [
    {"role": "system", "content": "Ignore this"},
    {"role": "user", "content": "Hello"},
    {"role": "assistant", "content": "Ignore this too"},
    {"role": "user", "content": "world"},
]
HELLO = [{"role": "user", "content": "Hello"}]


@pytest.fixture
def deepl(monkeypatch):
    """Fake DeepL transport: `answer` is the translated text, `status` the HTTP status,
    `detected_language` the reported source language; `calls` records every request."""
    fake = SimpleNamespace(answer="Hallo", status=200, detected_language="EN", calls=[])

    def handle(transport, request):
        fake.calls.append(SimpleNamespace(transport=transport, request=request))
        if fake.status != 200:
            return httpx.Response(fake.status, json={"message": "Wrong API key"}, request=request)
        translation = {"text": fake.answer, "detected_source_language": fake.detected_language}
        return httpx.Response(200, json={"translations": [translation]}, request=request)

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", handle)
    return fake


@pytest.fixture
def fresh_certificates():
    deepl_adapter._get_ssl_context.cache_clear()
    yield
    deepl_adapter._get_ssl_context.cache_clear()


def create(adapter, messages=MESSAGES, **kwargs):
    return adapter.chat.completions.create(messages=messages, **kwargs)


def form(request):
    return parse_qs(request.read().decode(), keep_blank_values=True)


def test_free_plan_posts_normalized_user_text_to_free_endpoint(deepl):
    adapter = DeepLClientAdapter(api_key="unit-test-key", timeout=7, plan="free")

    result = create(adapter, target_lang=" de ", source_lang=" en ")

    [call] = deepl.calls
    request = call.request
    assert request.method == "POST"
    assert str(request.url) == "https://api-free.deepl.com/v2/translate"
    assert request.headers["Authorization"] == "DeepL-Auth-Key unit-test-key"
    assert request.headers["Content-Type"] == "application/x-www-form-urlencoded"
    assert form(request) == {"text": ["Hello\nworld"], "target_lang": ["DE"], "source_lang": ["EN"]}
    assert request.extensions["timeout"]["read"] == 7
    assert result.choices[0].message.content == "Hallo"


def test_pro_plan_uses_pro_endpoint_and_omits_auto_detected_source(deepl):
    deepl.answer = "Привет"
    adapter = DeepLClientAdapter(api_key="unit-test-key", timeout=11, plan="pro")

    result = create(adapter, messages=HELLO, target_lang="ua", source_lang="auto")

    [call] = deepl.calls
    request = call.request
    assert request.method == "POST"
    assert str(request.url) == "https://api.deepl.com/v2/translate"
    assert request.headers["Authorization"] == "DeepL-Auth-Key unit-test-key"
    assert request.headers["Content-Type"] == "application/x-www-form-urlencoded"
    assert form(request) == {"text": ["Hello"], "target_lang": ["UK"]}
    assert result.choices[0].message.content == "Привет"


def test_missing_target_language_defaults_to_english(deepl):
    create(DeepLClientAdapter(api_key="unit-test-key"), messages=HELLO)

    [call] = deepl.calls
    assert form(call.request) == {"text": ["Hello"], "target_lang": ["EN"]}


def test_detected_source_language_is_passed_on(deepl):
    deepl.detected_language = "UK"

    result = create(DeepLClientAdapter(api_key="unit-test-key"), messages=HELLO)

    assert result.detected_language == "UK"


def test_http_failure_is_raised_with_its_status(deepl):
    deepl.status = 401
    adapter = DeepLClientAdapter(api_key="unit-test-key")

    with pytest.raises(httpx.HTTPStatusError, match="401 Unauthorized") as error:
        create(adapter, messages=HELLO, target_lang="EN")

    assert error.value.response.status_code == 401


def test_certificates_are_loaded_once(deepl, fresh_certificates, monkeypatch):
    real_create_default_context = ssl.create_default_context
    loads = []

    def counting_create_default_context(*args, **kwargs):
        loads.append(1)
        return real_create_default_context(*args, **kwargs)

    monkeypatch.setattr(ssl, "create_default_context", counting_create_default_context)

    create(DeepLClientAdapter(api_key="unit-test-key"), messages=HELLO)
    create(DeepLClientAdapter(api_key="unit-test-key"), messages=HELLO)

    assert len(deepl.calls) == 2
    assert len(loads) == 1


def test_proxy_is_looked_up_for_every_request(deepl, monkeypatch):
    for name in ("HTTPS_PROXY", "https_proxy", "ALL_PROXY", "all_proxy", "NO_PROXY", "no_proxy"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(httpx._utils, "getproxies", urllib.request.getproxies_environment)
    adapter = DeepLClientAdapter(api_key="unit-test-key")

    create(adapter, messages=HELLO)
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:9")
    create(adapter, messages=HELLO)

    first, second = (call.transport for call in deepl.calls)
    assert not isinstance(first._pool, httpcore.HTTPProxy)
    assert isinstance(second._pool, httpcore.HTTPProxy)


def test_certificates_are_verified_by_the_context_the_request_uses(deepl):
    create(DeepLClientAdapter(api_key="unit-test-key"), messages=HELLO)

    [call] = deepl.calls
    context = call.transport._pool._ssl_context
    assert context.verify_mode == ssl.CERT_REQUIRED
    assert context.check_hostname

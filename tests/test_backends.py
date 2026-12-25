"""Backend selection and mocked HTTP tests."""

from __future__ import annotations

import json

import httpx
import pytest

from token_offload.backends import (
    BackendError,
    HuggingFaceBackend,
    OpenAICompatibleBackend,
    create_backend,
)


def _ok_response(request: httpx.Request, content: str = "hello") -> httpx.Response:
    payload = {
        "choices": [{"message": {"content": content}}],
        "usage": {"prompt_tokens": 11, "completion_tokens": 7},
    }
    return httpx.Response(200, json=payload, request=request)


def test_create_backend_selects_hf_and_openai() -> None:
    hf = create_backend("hf", hf_base_url="https://router.example/v1")
    openai = create_backend("openai", base_url="http://localhost:11434/v1")
    assert isinstance(hf, HuggingFaceBackend)
    assert hf.name == "hf"
    assert isinstance(openai, OpenAICompatibleBackend)
    assert openai.name == "openai"


def test_create_backend_rejects_unknown_name() -> None:
    with pytest.raises(BackendError, match="backend"):
        create_backend("anthropic")


def test_hf_missing_key_raises_on_live_call(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("HF_TOKEN", raising=False)
    monkeypatch.delenv("HUGGINGFACEHUB_API_TOKEN", raising=False)
    backend = HuggingFaceBackend(hf_base_url="https://router.example/v1")
    with pytest.raises(BackendError, match="HF_TOKEN|HUGGINGFACEHUB_API_TOKEN"):
        backend.complete([{"role": "user", "content": "hi"}], model="some-model")


def test_hf_uses_env_token_and_mocked_http(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HF_TOKEN", "hf-secret-token")
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["authorization"] = request.headers.get("Authorization")
        captured["body"] = json.loads(request.content.decode("utf-8"))
        return _ok_response(request, content="from-hf")

    client = httpx.Client(transport=httpx.MockTransport(handler))
    backend = HuggingFaceBackend(hf_base_url="https://router.example/v1", client=client)
    result = backend.complete([{"role": "user", "content": "hi"}], model="Kimi-K2-Instruct")
    assert result.content == "from-hf"
    assert result.prompt_tokens == 11
    assert result.completion_tokens == 7
    assert result.model == "Kimi-K2-Instruct"
    assert result.latency_ms >= 0
    assert captured["url"] == "https://router.example/v1/chat/completions"
    assert captured["authorization"] == "Bearer hf-secret-token"
    assert captured["body"]["model"] == "Kimi-K2-Instruct"


def test_hf_falls_back_to_huggingfacehub_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("HF_TOKEN", raising=False)
    monkeypatch.setenv("HUGGINGFACEHUB_API_TOKEN", "hub-token")

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("Authorization") == "Bearer hub-token"
        return _ok_response(request)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    backend = HuggingFaceBackend(client=client)
    backend.complete([{"role": "user", "content": "hi"}], model="m")


def test_openai_backend_mocked_http_without_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["authorization"] = request.headers.get("Authorization")
        return _ok_response(request, content="from-ollama")

    client = httpx.Client(transport=httpx.MockTransport(handler))
    backend = OpenAICompatibleBackend(base_url="http://localhost:11434/v1", client=client)
    result = backend.complete([{"role": "user", "content": "hi"}], model="local-model")
    assert result.content == "from-ollama"
    assert captured["url"] == "http://localhost:11434/v1/chat/completions"
    assert captured["authorization"] is None


def test_openai_backend_sends_optional_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("Authorization") == "Bearer sk-test"
        return _ok_response(request)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    backend = OpenAICompatibleBackend(client=client)
    backend.complete([{"role": "user", "content": "hi"}], model="m")


def test_backend_http_error_becomes_backend_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="boom", request=request)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    backend = OpenAICompatibleBackend(client=client)
    with pytest.raises(BackendError, match="500"):
        backend.complete([{"role": "user", "content": "hi"}], model="m")


def test_backend_error_does_not_include_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HF_TOKEN", "super-secret-hf-key")

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, text="nope", request=request)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    backend = HuggingFaceBackend(client=client)
    with pytest.raises(BackendError) as excinfo:
        backend.complete([{"role": "user", "content": "hi"}], model="m")
    assert "super-secret-hf-key" not in str(excinfo.value)


def test_default_http_timeouts_are_300_seconds() -> None:
    from token_offload.backends import _HttpBackend

    assert _HttpBackend("http://localhost:11434/v1").timeout == 300.0
    assert HuggingFaceBackend().timeout == 300.0
    assert OpenAICompatibleBackend().timeout == 300.0


def test_openai_backend_strips_local_prefix_from_outbound_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = json.loads(request.content.decode("utf-8"))
        return _ok_response(request)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    backend = OpenAICompatibleBackend(
        base_url="http://localhost:11434/v1",
        client=client,
        local_prefixes=("local/",),
    )
    result = backend.complete(
        [{"role": "user", "content": "hi"}],
        model="local/cpu-model",
    )
    assert captured["body"]["model"] == "cpu-model"
    assert result.model == "local/cpu-model"


def test_openai_backend_leaves_unprefixed_model_unchanged(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = json.loads(request.content.decode("utf-8"))
        return _ok_response(request)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    backend = OpenAICompatibleBackend(
        base_url="http://localhost:11434/v1",
        client=client,
        local_prefixes=("local/",),
    )
    result = backend.complete([{"role": "user", "content": "hi"}], model="cpu-model")
    assert captured["body"]["model"] == "cpu-model"
    assert result.model == "cpu-model"


def test_openai_backend_refuses_api_key_over_plain_http_to_remote_host(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "sk-remote-secret")
    called = False

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal called
        called = True
        return _ok_response(request)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    backend = OpenAICompatibleBackend(base_url="http://api.example.com/v1", client=client)
    with pytest.raises(BackendError, match=r"plain http://.*non-localhost"):
        backend.complete([{"role": "user", "content": "hi"}], model="test-model")
    assert not called


def test_hf_backend_refuses_api_key_over_plain_http_to_remote_host(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("HF_TOKEN", "hf-remote-secret")
    called = False

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal called
        called = True
        return _ok_response(request)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    backend = HuggingFaceBackend(hf_base_url="http://router.example.com/v1", client=client)
    with pytest.raises(BackendError, match=r"plain http://.*non-localhost"):
        backend.complete([{"role": "user", "content": "hi"}], model="test-model")
    assert not called


@pytest.mark.parametrize(
    "base_url",
    [
        "http://localhost:11434/v1",
        "http://127.0.0.1:11434/v1",
        "http://[::1]:11434/v1",
        "https://api.example.com/v1",
    ],
)
def test_openai_backend_allows_api_key_for_localhost_and_https(
    base_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "sk-allowed-secret")

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == "Bearer sk-allowed-secret"
        return _ok_response(request)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    backend = OpenAICompatibleBackend(base_url=base_url, client=client)
    result = backend.complete([{"role": "user", "content": "hi"}], model="test-model")
    assert result.content


def test_openai_backend_allows_remote_http_without_api_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    def handler(request: httpx.Request) -> httpx.Response:
        assert "Authorization" not in request.headers
        return _ok_response(request)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    backend = OpenAICompatibleBackend(base_url="http://lan-ollama.local:11434/v1", client=client)
    result = backend.complete([{"role": "user", "content": "hi"}], model="test-model")
    assert result.content

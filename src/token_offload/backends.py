"""HTTP backends for Hugging Face and OpenAI-compatible chat completions."""

from __future__ import annotations

import os
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx
import yaml

DEFAULT_HF_BASE_URL = "https://router.huggingface.co/v1"
DEFAULT_OPENAI_BASE_URL = "http://localhost:11434/v1"
DEFAULT_HTTP_TIMEOUT = 300.0
OLLAMA_DIGEST_TIMEOUT = 2.0
FALLBACK_LOCAL_PREFIXES = ("local/",)
LOCALHOST_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


class BackendError(RuntimeError):
    """Raised when a model backend cannot complete a request."""


@dataclass
class BackendResponse:
    content: str
    prompt_tokens: int
    completion_tokens: int
    latency_ms: int
    model: str


class Backend(ABC):
    name: str
    temperature: float | None = None
    max_tokens: int | None = None

    @abstractmethod
    def complete(self, messages: list[dict[str, str]], model: str) -> BackendResponse:
        raise NotImplementedError

    def model_digest(self, model: str) -> str | None:
        return None


def _chat_url(base_url: str) -> str:
    return f"{base_url.rstrip('/')}/chat/completions"


def _ollama_tags_url(base_url: str) -> str:
    root = base_url.rstrip("/")
    if root.endswith("/v1"):
        root = root[:-3]
    return f"{root}/api/tags"


def _default_prices_path() -> Path:
    cwd = Path.cwd() / "prices.yaml"
    if cwd.is_file():
        return cwd
    return Path(__file__).resolve().parent.parent.parent / "prices.yaml"


def load_default_local_prefixes() -> tuple[str, ...]:
    """Load local model prefixes from the default prices file when present."""
    path = _default_prices_path()
    if not path.is_file():
        return FALLBACK_LOCAL_PREFIXES
    try:
        with path.open(encoding="utf-8") as handle:
            data = yaml.safe_load(handle) or {}
    except (OSError, yaml.YAMLError):
        return FALLBACK_LOCAL_PREFIXES
    if not isinstance(data, dict):
        return FALLBACK_LOCAL_PREFIXES
    prefixes = data.get("local_prefixes") or []
    cleaned = tuple(str(item) for item in prefixes if str(item).strip())
    return cleaned or FALLBACK_LOCAL_PREFIXES


def _normalise_local_prefixes(
    local_prefixes: tuple[str, ...] | list[str] | None,
) -> tuple[str, ...]:
    if local_prefixes is None:
        return load_default_local_prefixes()
    return tuple(str(item) for item in local_prefixes)


def _strip_local_prefix(model: str, prefixes: tuple[str, ...]) -> str:
    for prefix in prefixes:
        if prefix and model.startswith(prefix):
            stripped = model[len(prefix) :]
            if stripped:
                return stripped
    return model


def _validate_api_key_transport(base_url: str, api_key: str | None) -> None:
    if not api_key:
        return
    parsed = urlparse(base_url)
    scheme = (parsed.scheme or "").lower()
    host = (parsed.hostname or "").lower()
    if scheme == "http" and host not in LOCALHOST_HOSTS:
        raise BackendError(
            f"Refusing to send API key over plain http:// to non-localhost host "
            f"{host or base_url!r}; use https:// or a localhost address"
        )


def _redact(text: str, secrets: list[str | None]) -> str:
    redacted = text
    for secret in secrets:
        if secret:
            redacted = redacted.replace(secret, "[redacted]")
    return redacted


def _parse_completion(payload: dict[str, Any], model: str, latency_ms: int) -> BackendResponse:
    try:
        content = payload["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise BackendError("Backend response missing choices[0].message.content") from exc
    if content is None:
        raise BackendError("Backend response content is empty")
    usage = payload.get("usage") or {}
    prompt_tokens = int(usage.get("prompt_tokens") or 0)
    completion_tokens = int(usage.get("completion_tokens") or 0)
    return BackendResponse(
        content=str(content),
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        latency_ms=latency_ms,
        model=model,
    )


class _HttpBackend(Backend):
    def __init__(
        self,
        base_url: str,
        timeout: float = DEFAULT_HTTP_TIMEOUT,
        client: httpx.Client | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self._client = client
        self.temperature = temperature
        self.max_tokens = max_tokens

    def _headers(self) -> dict[str, str]:
        return {"Content-Type": "application/json"}

    def _api_key(self) -> str | None:
        return None

    def _ensure_ready(self) -> None:
        return None

    def _outbound_model(self, model: str) -> str:
        return model

    def complete(self, messages: list[dict[str, str]], model: str) -> BackendResponse:
        self._ensure_ready()
        _validate_api_key_transport(self.base_url, self._api_key())
        url = _chat_url(self.base_url)
        headers = self._headers()
        body: dict[str, Any] = {"model": self._outbound_model(model), "messages": messages}
        if self.temperature is not None:
            body["temperature"] = self.temperature
        if self.max_tokens is not None:
            body["max_tokens"] = self.max_tokens
        started = time.perf_counter()
        client = self._client or httpx.Client(timeout=self.timeout)
        owns_client = self._client is None
        try:
            response = client.post(url, headers=headers, json=body)
        except httpx.HTTPError as exc:
            raise BackendError(
                _redact(f"HTTP request to backend {self.name} failed: {exc}", [self._api_key()])
            ) from None
        finally:
            if owns_client:
                client.close()
        latency_ms = int((time.perf_counter() - started) * 1000)
        if response.status_code >= 400:
            detail = _redact(response.text[:300], [self._api_key()])
            raise BackendError(
                f"Backend {self.name} returned HTTP {response.status_code}: {detail}"
            )
        try:
            payload = response.json()
        except ValueError as exc:
            raise BackendError(f"Backend {self.name} returned invalid JSON") from exc
        if not isinstance(payload, dict):
            raise BackendError(f"Backend {self.name} returned a non-object JSON payload")
        return _parse_completion(payload, model=model, latency_ms=latency_ms)


class HuggingFaceBackend(_HttpBackend):
    name = "hf"

    def __init__(
        self,
        hf_base_url: str | None = None,
        timeout: float = DEFAULT_HTTP_TIMEOUT,
        client: httpx.Client | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> None:
        super().__init__(
            base_url=hf_base_url or DEFAULT_HF_BASE_URL,
            timeout=timeout,
            client=client,
            temperature=temperature,
            max_tokens=max_tokens,
        )

    def _api_key(self) -> str | None:
        return os.environ.get("HF_TOKEN") or os.environ.get("HUGGINGFACEHUB_API_TOKEN")

    def _ensure_ready(self) -> None:
        if not self._api_key():
            raise BackendError(
                "Hugging Face API key missing: set HF_TOKEN or HUGGINGFACEHUB_API_TOKEN"
            )

    def _headers(self) -> dict[str, str]:
        headers = super()._headers()
        key = self._api_key()
        if key:
            headers["Authorization"] = f"Bearer {key}"
        return headers


class OpenAICompatibleBackend(_HttpBackend):
    name = "openai"

    def __init__(
        self,
        base_url: str | None = None,
        timeout: float = DEFAULT_HTTP_TIMEOUT,
        client: httpx.Client | None = None,
        local_prefixes: tuple[str, ...] | list[str] | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> None:
        super().__init__(
            base_url=base_url or DEFAULT_OPENAI_BASE_URL,
            timeout=timeout,
            client=client,
            temperature=temperature,
            max_tokens=max_tokens,
        )
        self.local_prefixes = _normalise_local_prefixes(local_prefixes)

    def _outbound_model(self, model: str) -> str:
        return _strip_local_prefix(model, self.local_prefixes)

    def _api_key(self) -> str | None:
        key = os.environ.get("OPENAI_API_KEY")
        return key or None

    def _headers(self) -> dict[str, str]:
        headers = super()._headers()
        key = self._api_key()
        if key:
            headers["Authorization"] = f"Bearer {key}"
        return headers

    def _is_ollama_target(self, model: str) -> bool:
        return model.startswith("ollama/")

    def model_digest(self, model: str) -> str | None:
        """Best-effort Ollama model digest lookup via /api/tags."""
        if not self._is_ollama_target(model):
            return None
        target = self._outbound_model(model)
        url = _ollama_tags_url(self.base_url)
        client = self._client or httpx.Client(timeout=OLLAMA_DIGEST_TIMEOUT)
        owns_client = self._client is None
        try:
            response = client.get(url)
            if response.status_code >= 400:
                return None
            payload = response.json()
        except (httpx.HTTPError, ValueError):
            return None
        finally:
            if owns_client:
                client.close()
        if not isinstance(payload, dict):
            return None
        models = payload.get("models")
        if not isinstance(models, list):
            return None
        candidates = {target}
        if ":" not in target:
            candidates.add(f"{target}:latest")
        for item in models:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name") or "")
            alt = str(item.get("model") or "")
            if name in candidates or alt in candidates:
                digest = item.get("digest")
                if digest is not None and str(digest).strip():
                    return str(digest).strip()
        return None


def create_backend(
    backend_name: str,
    base_url: str | None = None,
    hf_base_url: str | None = None,
    client: httpx.Client | None = None,
    temperature: float | None = None,
    max_tokens: int | None = None,
) -> Backend:
    name = backend_name.strip().lower()
    if name == "hf":
        return HuggingFaceBackend(
            hf_base_url=hf_base_url,
            client=client,
            temperature=temperature,
            max_tokens=max_tokens,
        )
    if name == "openai":
        return OpenAICompatibleBackend(
            base_url=base_url,
            client=client,
            temperature=temperature,
            max_tokens=max_tokens,
        )
    raise BackendError(f"Unknown backend {backend_name!r}; expected hf or openai")

"""Tests for run metadata logging, Ollama digest lookup, and cost backward compatibility."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from token_offload.backends import Backend, BackendResponse, OpenAICompatibleBackend
from token_offload.config import RuntimeConfig
from token_offload.cost import calculate_costs, load_prices, read_log
from token_offload.executor import execute_run


def _write_minimal_project(project_dir: Path) -> None:
    files_dir = project_dir / "project-files"
    files_dir.mkdir(parents=True, exist_ok=True)
    (files_dir / "build-plan.md").write_text(
        """# Plan

## Step: S1
- **ID:** S1
- **Goal:** Create a marker file
- **Target file(s):** hello.txt
- **Spec:** Write hello.txt with hi.
- **Dependencies:** none
- **Tier:** daily
""",
        encoding="utf-8",
    )
    (files_dir / "end-state.md").write_text(
        """# End State

## Step: S1
- **Acceptance criteria:**
  - hello.txt exists
- **Verification:** `python3 -c "from pathlib import Path; assert Path('hello.txt').is_file()"`
""",
        encoding="utf-8",
    )


class _StubBackend(Backend):
    name = "stub"

    def __init__(
        self,
        *,
        temperature: float | None = None,
        max_tokens: int | None = None,
        digest: str | None = None,
    ) -> None:
        self.temperature = temperature
        self.max_tokens = max_tokens
        self._digest = digest
        self.digest_calls: list[str] = []

    def complete(self, messages: list[dict[str, str]], model: str) -> BackendResponse:
        return BackendResponse(
            content='{"files": [{"path": "hello.txt", "content": "hi"}]}',
            prompt_tokens=10,
            completion_tokens=5,
            latency_ms=42,
            model=model,
        )

    def model_digest(self, model: str) -> str | None:
        self.digest_calls.append(model)
        return self._digest


def test_execute_run_logs_metadata_fields(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _write_minimal_project(tmp_path)
    monkeypatch.setattr(
        "token_offload.executor._git_commit_sha",
        lambda _path: "abc123def456",
    )
    backend = _StubBackend(temperature=0.2, max_tokens=1024, digest="sha256:deadbeef")
    config = RuntimeConfig(tier_models={"daily": "ollama/test-coder:7b"})
    log_path = tmp_path / "run.jsonl"

    result = execute_run(tmp_path, config, backend=backend, log_path=log_path)
    assert result.steps["S1"].status == "pass"

    records = read_log(log_path)
    assert len(records) == 1
    assert records[0]["commit_sha"] == "abc123def456"
    assert records[0]["temperature"] == 0.2
    assert records[0]["max_tokens"] == 1024
    assert records[0]["model_digest"] == "sha256:deadbeef"
    assert backend.digest_calls == ["ollama/test-coder:7b"]


def test_execute_run_metadata_fallbacks_to_none(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write_minimal_project(tmp_path)
    monkeypatch.setattr("token_offload.executor._git_commit_sha", lambda _path: None)
    backend = _StubBackend()
    config = RuntimeConfig(tier_models={"daily": "local/demo"})
    log_path = tmp_path / "run.jsonl"

    execute_run(tmp_path, config, backend=backend, log_path=log_path)
    records = read_log(log_path)
    assert len(records) == 1
    assert records[0]["commit_sha"] is None
    assert records[0]["temperature"] is None
    assert records[0]["max_tokens"] is None
    assert records[0]["model_digest"] is None


def test_dry_run_makes_no_git_or_network_calls(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write_minimal_project(tmp_path)

    def _boom(*_args: object, **_kwargs: object) -> object:
        raise AssertionError("dry-run must not invoke git or network helpers")

    monkeypatch.setattr("token_offload.executor._git_commit_sha", _boom)
    monkeypatch.setattr("token_offload.executor.create_backend", _boom)
    config = RuntimeConfig(tier_models={"daily": "ollama/test-coder:7b"})

    result = execute_run(tmp_path, config, dry_run=True)
    assert result.dry_run is True


def test_ollama_model_digest_lookup_and_non_ollama_skip() -> None:
    seen_urls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_urls.append(str(request.url))
        return httpx.Response(
            200,
            json={
                "models": [
                    {
                        "name": "test-coder:7b",
                        "digest": "sha256:1122334455",
                    }
                ]
            },
        )

    client = httpx.Client(transport=httpx.MockTransport(handler))
    local_backend = OpenAICompatibleBackend(
        base_url="http://localhost:11434/v1",
        client=client,
        local_prefixes=("ollama/", "local/"),
    )
    assert local_backend.model_digest("ollama/test-coder:7b") == "sha256:1122334455"
    assert seen_urls == ["http://localhost:11434/api/tags"]

    # Remote non-Ollama endpoint should not query /api/tags.
    remote_backend = OpenAICompatibleBackend(
        base_url="https://api.example.com/v1",
        client=client,
        local_prefixes=("ollama/", "local/"),
    )
    assert remote_backend.model_digest("cloud-model-a") is None
    assert len(seen_urls) == 1


def test_ollama_model_digest_returns_none_on_error() -> None:
    def failing_handler(_request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused")

    client = httpx.Client(transport=httpx.MockTransport(failing_handler))
    backend = OpenAICompatibleBackend(
        base_url="http://localhost:11434/v1",
        client=client,
        local_prefixes=("ollama/",),
    )
    assert backend.model_digest("ollama/test-coder:7b") is None


def test_cost_backward_compatible_with_legacy_jsonl_without_metadata(tmp_path: Path) -> None:
    legacy_log = tmp_path / "legacy.jsonl"
    legacy_row = {
        "step_id": "S1",
        "tier": "daily",
        "model": "ollama/test-coder:7b",
        "prompt_tokens": 100,
        "completion_tokens": 50,
        "latency_ms": 1000,
        "status": "pass",
        "attempt": 1,
        "timestamp": "2026-12-23T19:00:00Z",
    }
    legacy_log.write_text(json.dumps(legacy_row) + "\n", encoding="utf-8")

    prices_path = Path(__file__).resolve().parent.parent / "prices.yaml"
    records = read_log(legacy_log)
    summary = calculate_costs(records, load_prices(prices_path))
    assert len(summary.rows) == 1
    assert summary.total_usd == 0.0

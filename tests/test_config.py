"""Config loading, tier routing, and override precedence tests."""

from __future__ import annotations

from pathlib import Path

import pytest

from token_offload.config import ConfigError, load_runtime_config, parse_tier_model_overrides


def test_load_default_tiers_from_config(config_path: Path) -> None:
    cfg = load_runtime_config(config_path=config_path)
    assert cfg.tier_models["heavy"] == "Qwen3-Coder-480B-A35B-Instruct"
    assert cfg.tier_models["daily"] == "Qwen3-Coder-30B-A3B-Instruct"
    assert cfg.tier_models["prose"] == "Kimi-K2-Instruct"
    assert cfg.backend == "openai"
    assert cfg.base_url == "http://localhost:11434/v1"
    assert cfg.hf_base_url == "https://router.huggingface.co/v1"


def test_cli_tier_model_override(config_path: Path) -> None:
    overrides = parse_tier_model_overrides(["daily=ollama/qwen2.5-coder:7b"])
    cfg = load_runtime_config(config_path=config_path, tier_overrides=overrides)
    assert cfg.tier_models["daily"] == "ollama/qwen2.5-coder:7b"
    assert cfg.model_for_tier("daily") == "ollama/qwen2.5-coder:7b"
    assert cfg.model_for_tier("heavy") == "Qwen3-Coder-480B-A35B-Instruct"


def test_invalid_tier_override_rejected() -> None:
    with pytest.raises(ConfigError, match="tier"):
        parse_tier_model_overrides(["cheap=some-model"])
    with pytest.raises(ConfigError, match="tier=model"):
        parse_tier_model_overrides(["daily"])


def test_backend_precedence_cli_over_env_over_config(
    config_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TOKEN_OFFLOAD_BACKEND", "hf")
    monkeypatch.setenv("TOKEN_OFFLOAD_BASE_URL", "http://env.example/v1")
    cfg = load_runtime_config(config_path=config_path)
    assert cfg.backend == "hf"
    assert cfg.base_url == "http://env.example/v1"

    cfg = load_runtime_config(
        config_path=config_path,
        backend="openai",
        base_url="http://cli.example/v1",
    )
    assert cfg.backend == "openai"
    assert cfg.base_url == "http://cli.example/v1"


def test_config_used_when_cli_and_env_absent(
    config_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("TOKEN_OFFLOAD_BACKEND", raising=False)
    monkeypatch.delenv("TOKEN_OFFLOAD_BASE_URL", raising=False)
    cfg = load_runtime_config(config_path=config_path)
    assert cfg.backend == "openai"
    assert cfg.base_url == "http://localhost:11434/v1"


def test_missing_explicit_config_is_rejected(tmp_path: Path) -> None:
    missing = tmp_path / "missing.yaml"
    with pytest.raises(ConfigError, match="not found"):
        load_runtime_config(config_path=missing)


def test_backend_defaults_when_config_omits_them(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("TOKEN_OFFLOAD_BACKEND", raising=False)
    monkeypatch.delenv("TOKEN_OFFLOAD_BASE_URL", raising=False)
    path = tmp_path / "config.yaml"
    path.write_text("tiers:\n  daily: local-daily\n", encoding="utf-8")
    cfg = load_runtime_config(config_path=path)
    assert cfg.backend == "openai"
    assert cfg.base_url == "http://localhost:11434/v1"
    assert cfg.hf_base_url == "https://router.huggingface.co/v1"
    assert cfg.model_for_tier("daily") == "local-daily"

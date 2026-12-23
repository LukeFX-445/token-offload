"""Load config.yaml and apply CLI/environment overrides."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

DEFAULT_TIERS = {
    "heavy": "Qwen3-Coder-480B-A35B-Instruct",
    "daily": "Qwen3-Coder-30B-A3B-Instruct",
    "prose": "Kimi-K2-Instruct",
}
DEFAULT_BACKEND = "openai"
DEFAULT_BASE_URL = "http://localhost:11434/v1"
DEFAULT_HF_BASE_URL = "https://router.huggingface.co/v1"
VALID_TIERS = frozenset(DEFAULT_TIERS)
VALID_BACKENDS = frozenset({"hf", "openai"})


class ConfigError(ValueError):
    """Raised when configuration or CLI overrides are invalid."""


@dataclass
class RuntimeConfig:
    tier_models: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_TIERS))
    backend: str = DEFAULT_BACKEND
    base_url: str = DEFAULT_BASE_URL
    hf_base_url: str = DEFAULT_HF_BASE_URL
    config_path: Path | None = None

    def model_for_tier(self, tier: str) -> str:
        try:
            return self.tier_models[tier]
        except KeyError as exc:
            raise ConfigError(f"Unknown tier {tier!r}") from exc

    def active_base_url(self) -> str:
        if self.backend == "hf":
            return self.hf_base_url
        return self.base_url


def parse_tier_model_overrides(values: list[str] | None) -> dict[str, str]:
    overrides: dict[str, str] = {}
    for item in values or []:
        if "=" not in item:
            raise ConfigError(f"Invalid --tier-model value {item!r}; expected tier=model")
        tier, model = item.split("=", 1)
        tier = tier.strip().lower()
        model = model.strip()
        if tier not in VALID_TIERS:
            raise ConfigError(
                f"Invalid tier {tier!r} in --tier-model; expected heavy, daily, or prose"
            )
        if not model:
            raise ConfigError(f"Invalid --tier-model value {item!r}; model is empty")
        overrides[tier] = model
    return overrides


def _read_yaml(path: Path) -> dict[str, Any]:
    with path.open(encoding="utf-8") as handle:
        data = yaml.safe_load(handle) or {}
    if not isinstance(data, dict):
        raise ConfigError(f"Config file {path} must contain a mapping")
    return data


def _discover_config_path(explicit: Path | None) -> Path | None:
    if explicit is not None:
        return explicit
    cwd_candidate = Path.cwd() / "config.yaml"
    if cwd_candidate.is_file():
        return cwd_candidate
    return None


def load_runtime_config(
    config_path: Path | str | None = None,
    backend: str | None = None,
    base_url: str | None = None,
    tier_overrides: dict[str, str] | None = None,
    allow_missing_config: bool = False,
) -> RuntimeConfig:
    """Load runtime settings with CLI > env > config > defaults precedence."""
    explicit = Path(config_path) if config_path is not None else None
    resolved = _discover_config_path(explicit)
    data: dict[str, Any] = {}
    loaded_path: Path | None = None

    if resolved is not None:
        if resolved.is_file():
            data = _read_yaml(resolved)
            loaded_path = resolved
        elif explicit is not None and not allow_missing_config:
            raise ConfigError(f"Config file not found: {resolved}")
        elif not allow_missing_config and explicit is not None:
            raise ConfigError(f"Config file not found: {resolved}")

    tiers = dict(DEFAULT_TIERS)
    raw_tiers = data.get("tiers") or {}
    if raw_tiers and not isinstance(raw_tiers, dict):
        raise ConfigError("Config field 'tiers' must be a mapping")
    for key, value in raw_tiers.items():
        tier = str(key).strip().lower()
        if tier not in VALID_TIERS:
            raise ConfigError(f"Unknown tier {tier!r} in config")
        model = str(value).strip()
        if not model:
            raise ConfigError(f"Config tier {tier!r} has an empty model name")
        tiers[tier] = model
    if tier_overrides:
        tiers.update(tier_overrides)

    file_backend = str(data["backend"]).strip() if data.get("backend") else DEFAULT_BACKEND
    file_base_url = str(data["base_url"]).strip() if data.get("base_url") else DEFAULT_BASE_URL
    file_hf_base_url = (
        str(data["hf_base_url"]).strip() if data.get("hf_base_url") else DEFAULT_HF_BASE_URL
    )

    env_backend = os.environ.get("TOKEN_OFFLOAD_BACKEND")
    env_base_url = os.environ.get("TOKEN_OFFLOAD_BASE_URL")

    chosen_backend = (backend or env_backend or file_backend or DEFAULT_BACKEND).strip().lower()
    if chosen_backend not in VALID_BACKENDS:
        raise ConfigError(f"Unknown backend {chosen_backend!r}; expected hf or openai")

    chosen_base_url = (base_url or env_base_url or file_base_url or DEFAULT_BASE_URL).strip()
    chosen_hf_base_url = file_hf_base_url
    if chosen_backend == "hf" and (base_url or env_base_url):
        chosen_hf_base_url = (base_url or env_base_url or file_hf_base_url).strip()

    return RuntimeConfig(
        tier_models=tiers,
        backend=chosen_backend,
        base_url=chosen_base_url,
        hf_base_url=chosen_hf_base_url,
        config_path=loaded_path,
    )

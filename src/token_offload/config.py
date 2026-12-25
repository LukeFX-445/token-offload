"""Load config.yaml and apply CLI/environment overrides."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

DEFAULT_BACKEND = "openai"
DEFAULT_BASE_URL = "http://localhost:11434/v1"
DEFAULT_HF_BASE_URL = "https://router.huggingface.co/v1"
VALID_TIERS = frozenset({"heavy", "daily", "prose"})
VALID_BACKENDS = frozenset({"hf", "openai"})
MISSING_CONFIG_MESSAGE = (
    "config.yaml not found. Create one with: cp config.example.yaml config.yaml"
)


class ConfigError(ValueError):
    """Raised when configuration or CLI overrides are invalid."""


@dataclass
class RuntimeConfig:
    tier_models: dict[str, str] = field(default_factory=dict)
    backend: str = DEFAULT_BACKEND
    base_url: str = DEFAULT_BASE_URL
    hf_base_url: str = DEFAULT_HF_BASE_URL
    verification_env: list[str] = field(default_factory=list)
    config_path: Path | None = None

    def model_for_tier(self, tier: str) -> str:
        if tier not in VALID_TIERS:
            raise ConfigError(f"Unknown tier {tier!r}")
        model = self.tier_models.get(tier)
        if model is None or not str(model).strip():
            raise ConfigError(
                f"No model configured for tier {tier!r}. "
                f"Set tiers.{tier} in config.yaml or pass --tier-model {tier}=<model>."
            )
        return str(model).strip()

    def configured_models(self) -> list[str]:
        """Return unique non-empty models assigned to any tier."""
        seen: list[str] = []
        for tier in ("heavy", "daily", "prose"):
            model = self.tier_models.get(tier)
            if model is None:
                continue
            cleaned = str(model).strip()
            if cleaned and cleaned not in seen:
                seen.append(cleaned)
        return seen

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


def _resolve_config_path(explicit: Path | None) -> Path:
    if explicit is not None:
        if not explicit.is_file():
            raise ConfigError(f"Config file not found: {explicit}")
        return explicit
    cwd_candidate = Path.cwd() / "config.yaml"
    if not cwd_candidate.is_file():
        raise ConfigError(MISSING_CONFIG_MESSAGE)
    return cwd_candidate


def _model_from_config_value(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _parse_verification_env(raw: Any) -> list[str]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ConfigError(
            "Config field 'verification_env' must be a list of environment variable names"
        )
    names: list[str] = []
    for item in raw:
        if not isinstance(item, str) or not item.strip():
            raise ConfigError(
                "Config field 'verification_env' must contain non-empty variable name strings"
            )
        cleaned = item.strip()
        if cleaned not in names:
            names.append(cleaned)
    return names


def load_runtime_config(
    config_path: Path | str | None = None,
    backend: str | None = None,
    base_url: str | None = None,
    tier_overrides: dict[str, str] | None = None,
) -> RuntimeConfig:
    """Load runtime settings with CLI > env > config > backend defaults precedence."""
    explicit = Path(config_path) if config_path is not None else None
    resolved = _resolve_config_path(explicit)
    data = _read_yaml(resolved)

    tiers: dict[str, str] = {}
    raw_tiers = data.get("tiers") or {}
    if raw_tiers and not isinstance(raw_tiers, dict):
        raise ConfigError("Config field 'tiers' must be a mapping")
    for key, value in raw_tiers.items():
        tier = str(key).strip().lower()
        if tier not in VALID_TIERS:
            raise ConfigError(f"Unknown tier {tier!r} in config")
        tiers[tier] = _model_from_config_value(value)
    if tier_overrides:
        tiers.update(tier_overrides)

    verification_env = _parse_verification_env(data.get("verification_env"))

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
        verification_env=verification_env,
        config_path=resolved,
    )

"""Regression checks that src contains no hard-coded model names."""

from __future__ import annotations

from pathlib import Path

import pytest

from token_offload.config import ConfigError, load_runtime_config

SRC_DIR = Path(__file__).resolve().parent.parent / "src" / "token_offload"


def test_src_has_no_hardcoded_model_names() -> None:
    needles = [
        "q" + "wen",
        "ki" + "mi",
        "moon" + "shot",
    ]
    matches: list[str] = []
    for path in sorted(SRC_DIR.glob("*.py")):
        text = path.read_text(encoding="utf-8").lower()
        for needle in needles:
            if needle in text:
                matches.append(f"{path.name}: {needle}")
    assert matches == []


@pytest.mark.parametrize(
    ("tier_value", "config_body"),
    [
        ("missing", "tiers:\n  heavy: other-model\n"),
        ("empty", "tiers:\n  daily: \"\"\n  heavy: other-model\n"),
        ("null", "tiers:\n  daily: null\n  heavy: other-model\n"),
    ],
)
def test_needed_tier_without_model_raises_clear_error(
    tmp_path: Path,
    tier_value: str,
    config_body: str,
) -> None:
    config_path = tmp_path / "config.yaml"
    config_path.write_text(config_body + "backend: openai\n", encoding="utf-8")
    cfg = load_runtime_config(config_path=config_path)
    with pytest.raises(
        ConfigError,
        match=r"No model configured for tier 'daily'.*config\.yaml.*--tier-model daily=",
    ):
        cfg.model_for_tier("daily")
    # Unused empty tiers are not required until a step asks for them.
    assert cfg.model_for_tier("heavy") == "other-model"
    assert tier_value in {"missing", "empty", "null"}

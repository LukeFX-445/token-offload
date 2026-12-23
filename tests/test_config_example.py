"""config.example.yaml, missing config.yaml, and CLI copy instructions."""

from __future__ import annotations

from pathlib import Path

import pytest

from token_offload.cli import main
from token_offload.config import ConfigError, load_runtime_config

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_config_example_exists_with_last_checked_and_user_choice_note() -> None:
    example = REPO_ROOT / "config.example.yaml"
    assert example.is_file()
    text = example.read_text(encoding="utf-8")
    assert "last checked:" in text
    lowered = text.lower()
    assert "example" in lowered
    assert "pick your own" in lowered or "choose your own" in lowered


def test_config_yaml_is_gitignored() -> None:
    gitignore = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8")
    lines = {line.strip() for line in gitignore.splitlines()}
    assert "config.yaml" in lines


def test_missing_cwd_config_raises_copy_instructions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    with pytest.raises(ConfigError, match=r"cp config\.example\.yaml config\.yaml"):
        load_runtime_config()


def test_present_cwd_config_loads(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "config.yaml").write_text(
        "tiers:\n  daily: local-daily\nbackend: openai\n",
        encoding="utf-8",
    )
    cfg = load_runtime_config()
    assert cfg.model_for_tier("daily") == "local-daily"
    assert cfg.config_path == tmp_path / "config.yaml"


def test_explicit_config_path_loads(tmp_path: Path) -> None:
    path = tmp_path / "custom.yaml"
    path.write_text("tiers:\n  prose: custom-prose\n", encoding="utf-8")
    cfg = load_runtime_config(config_path=path)
    assert cfg.model_for_tier("prose") == "custom-prose"


def test_explicit_missing_config_errors(tmp_path: Path) -> None:
    missing = tmp_path / "no-such.yaml"
    with pytest.raises(ConfigError, match="not found"):
        load_runtime_config(config_path=missing)


def test_cli_dry_run_without_config_exits_with_copy_instructions(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.chdir(tmp_path)
    code = main(
        [
            "run",
            str(REPO_ROOT / "examples" / "csv-stats-cli"),
            "--backend",
            "openai",
            "--base-url",
            "http://localhost:11434/v1",
            "--dry-run",
        ]
    )
    captured = capsys.readouterr()
    assert code != 0
    assert "cp config.example.yaml config.yaml" in captured.err
    assert captured.out == "" or "Traceback" not in captured.err
    assert "Traceback" not in captured.err

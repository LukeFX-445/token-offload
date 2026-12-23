"""CLI argument wiring tests."""

from __future__ import annotations

from pathlib import Path

import pytest

from token_offload.cli import main
from token_offload.cost import append_log_record


def test_cli_dry_run(
    project_dir: Path, config_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = main(
        [
            "run",
            str(project_dir),
            "--config",
            str(config_path),
            "--dry-run",
        ]
    )
    assert code == 0
    out = capsys.readouterr().out
    assert "S1" in out
    assert not (project_dir / "project-files" / "project-output").exists()


def test_cli_cost_report(
    tmp_path: Path, prices_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    log_path = tmp_path / "run.jsonl"
    append_log_record(
        log_path,
        {
            "step_id": "S1",
            "tier": "daily",
            "model": "Qwen3-Coder-30B-A3B-Instruct",
            "prompt_tokens": 1_000_000,
            "completion_tokens": 1_000_000,
            "latency_ms": 5,
            "status": "pass",
            "attempt": 1,
            "timestamp": "2026-12-23T18:00:00Z",
        },
    )
    code = main(["cost", str(log_path), "--prices", str(prices_path)])
    assert code == 0
    out = capsys.readouterr().out
    assert "0.75" in out or "0.750" in out
    assert "Qwen3-Coder-30B-A3B-Instruct" in out

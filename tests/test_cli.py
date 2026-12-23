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
    assert "priced as" not in out


def _write_cost_log(path: Path, records: list[dict[str, object]]) -> None:
    for record in records:
        append_log_record(path, record)


def _cost_record(step_id: str, tier: str, model: str) -> dict[str, object]:
    return {
        "step_id": step_id,
        "tier": tier,
        "model": model,
        "prompt_tokens": 1_000_000,
        "completion_tokens": 1_000_000,
        "latency_ms": 5,
        "status": "pass",
        "attempt": 1,
        "timestamp": "2026-12-23T18:00:00Z",
    }


def test_cli_cost_price_as_single_override(
    tmp_path: Path, prices_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    log_path = tmp_path / "run.jsonl"
    _write_cost_log(
        log_path,
        [
            _cost_record("S1", "daily", "local/cpu-model"),
            _cost_record("S2", "heavy", "local/cpu-model"),
        ],
    )
    code = main(
        [
            "cost",
            str(log_path),
            "--prices",
            str(prices_path),
            "--price-as",
            "daily=Qwen3-Coder-30B-A3B-Instruct",
        ]
    )
    assert code == 0
    out = capsys.readouterr().out
    assert "priced as Qwen3-Coder-30B-A3B-Instruct" in out
    assert "0.7500" in out or "0.75" in out
    assert "0.0000" in out


def test_cli_cost_price_as_multiple_overrides(
    tmp_path: Path, prices_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    log_path = tmp_path / "run.jsonl"
    _write_cost_log(
        log_path,
        [
            _cost_record("S1", "daily", "local/cpu-model"),
            _cost_record("S2", "heavy", "local/cpu-model"),
        ],
    )
    code = main(
        [
            "cost",
            str(log_path),
            "--prices",
            str(prices_path),
            "--price-as",
            "daily=Qwen3-Coder-30B-A3B-Instruct",
            "--price-as",
            "heavy=Qwen3-Coder-480B-A35B-Instruct",
        ]
    )
    assert code == 0
    out = capsys.readouterr().out
    assert "priced as Qwen3-Coder-30B-A3B-Instruct" in out
    assert "priced as Qwen3-Coder-480B-A35B-Instruct" in out
    assert "0.7500" in out or "0.75" in out
    assert "1.3000" in out or "1.30" in out or "1.3" in out


def test_cli_cost_without_price_as_keeps_local_zero(
    tmp_path: Path, prices_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    log_path = tmp_path / "run.jsonl"
    _write_cost_log(log_path, [_cost_record("S1", "daily", "local/cpu-model")])
    code = main(["cost", str(log_path), "--prices", str(prices_path)])
    assert code == 0
    out = capsys.readouterr().out
    assert "0.0000" in out or "0.00" in out
    assert "local/self-hosted" in out
    assert "priced as" not in out


def test_cli_cost_price_as_invalid_format(
    tmp_path: Path, prices_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    log_path = tmp_path / "run.jsonl"
    _write_cost_log(log_path, [_cost_record("S1", "daily", "local/cpu-model")])
    code = main(
        [
            "cost",
            str(log_path),
            "--prices",
            str(prices_path),
            "--price-as",
            "daily",
        ]
    )
    assert code == 1
    err = capsys.readouterr().err
    assert "--price-as" in err


def test_cli_cost_price_as_invalid_tier(
    tmp_path: Path, prices_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    log_path = tmp_path / "run.jsonl"
    _write_cost_log(log_path, [_cost_record("S1", "daily", "local/cpu-model")])
    code = main(
        [
            "cost",
            str(log_path),
            "--prices",
            str(prices_path),
            "--price-as",
            "medium=my-cloud-model",
        ]
    )
    assert code == 1
    err = capsys.readouterr().err
    assert "--price-as" in err
    assert "medium" in err or "tier" in err.lower()


def test_cli_cost_price_as_unknown_model_warning(
    tmp_path: Path, prices_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    log_path = tmp_path / "run.jsonl"
    _write_cost_log(log_path, [_cost_record("S1", "daily", "local/cpu-model")])
    code = main(
        [
            "cost",
            str(log_path),
            "--prices",
            str(prices_path),
            "--price-as",
            "daily=no-such-cloud-model",
        ]
    )
    assert code == 0
    out = capsys.readouterr().out
    assert "priced as unknown model no-such-cloud-model" in out
    assert "Warning:" in out
    assert "no-such-cloud-model" in out


def test_cli_cost_help_avoids_real_model_names(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        main(["cost", "--help"])
    lines: list[str] = []
    for line in capsys.readouterr().out.splitlines():
        stripped = line.strip()
        if lines and lines[-1].endswith("-"):
            lines[-1] += stripped
        else:
            lines.append(stripped)
    out = " ".join(lines).lower()
    assert "--price-as" in out
    assert "heavy=my-cloud-model" in out
    for needle in ("qwen", "kimi", "moonshot", "llama", "gpt-", "claude", "deepseek"):
        assert needle not in out

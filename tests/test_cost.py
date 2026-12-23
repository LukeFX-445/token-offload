"""JSONL log and cost calculation tests."""

from __future__ import annotations

from pathlib import Path

from token_offload.cost import (
    append_log_record,
    calculate_costs,
    format_cost_report,
    load_prices,
    read_log,
)


def test_jsonl_log_round_trip(tmp_path: Path) -> None:
    log_path = tmp_path / "run.jsonl"
    record = {
        "step_id": "S1",
        "tier": "daily",
        "model": "Qwen3-Coder-30B-A3B-Instruct",
        "prompt_tokens": 100,
        "completion_tokens": 40,
        "latency_ms": 12,
        "status": "pass",
        "attempt": 1,
        "timestamp": "2026-12-23T18:00:00Z",
    }
    append_log_record(log_path, record)
    append_log_record(
        log_path,
        {
            **record,
            "status": "fail",
            "attempt": 2,
            "error": "verification failed",
            "detail": "exit 1",
        },
    )
    rows = read_log(log_path)
    assert len(rows) == 2
    required = {
        "step_id",
        "tier",
        "model",
        "prompt_tokens",
        "completion_tokens",
        "latency_ms",
        "status",
        "attempt",
        "timestamp",
    }
    assert required.issubset(rows[0].keys())
    assert rows[1]["error"] == "verification failed"
    assert rows[1]["detail"] == "exit 1"


def test_cost_maths_canonical_alias_local_and_unknown(prices_path: Path) -> None:
    prices = load_prices(prices_path)
    records = [
        {
            "step_id": "S1",
            "tier": "heavy",
            "model": "Qwen3-Coder-480B-A35B-Instruct",
            "prompt_tokens": 1_000_000,
            "completion_tokens": 1_000_000,
            "latency_ms": 1,
            "status": "pass",
            "attempt": 1,
            "timestamp": "2026-12-23T18:00:00Z",
        },
        {
            "step_id": "S2",
            "tier": "daily",
            "model": "qwen/qwen3-coder-30b-a3b-instruct",
            "prompt_tokens": 2_000_000,
            "completion_tokens": 500_000,
            "latency_ms": 1,
            "status": "pass",
            "attempt": 1,
            "timestamp": "2026-12-23T18:00:00Z",
        },
        {
            "step_id": "S3",
            "tier": "daily",
            "model": "ollama/qwen2.5-coder:7b",
            "prompt_tokens": 9_000_000,
            "completion_tokens": 9_000_000,
            "latency_ms": 1,
            "status": "pass",
            "attempt": 1,
            "timestamp": "2026-12-23T18:00:00Z",
        },
        {
            "step_id": "S4",
            "tier": "prose",
            "model": "totally-unknown-model",
            "prompt_tokens": 1000,
            "completion_tokens": 1000,
            "latency_ms": 1,
            "status": "pass",
            "attempt": 1,
            "timestamp": "2026-12-23T18:00:00Z",
        },
    ]
    summary = calculate_costs(records, prices)
    by_step = {row.step_id: row for row in summary.rows}
    assert by_step["S1"].cost_usd == 1.30
    assert by_step["S2"].cost_usd == 0.60
    assert by_step["S3"].cost_usd == 0.0
    assert by_step["S3"].local is True
    assert "local/self-hosted" in by_step["S3"].label
    assert by_step["S4"].cost_usd is None
    assert by_step["S4"].unknown is True
    assert any("totally-unknown-model" in warning for warning in summary.warnings)
    report = format_cost_report(summary)
    assert "1.30" in report or "1.3" in report
    assert "unknown" in report.lower()
    assert "local/self-hosted" in report

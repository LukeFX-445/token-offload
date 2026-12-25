"""Parity tests verifying that the Rust core matches the Python implementation."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.conftest import VALID_BUILD_PLAN
from token_offload.cost import (
    calculate_costs,
    format_cost_report,
    load_prices,
    read_log,
)
from token_offload.parser import PlanParseError, load_build_plan, parse_build_plan

REPO_ROOT = Path(__file__).resolve().parent.parent
RUST_DIR = REPO_ROOT / "rust"

pytestmark = pytest.mark.skipif(
    shutil.which("cargo") is None,
    reason="cargo is not installed in this environment",
)


@pytest.fixture(scope="session")
def rust_bin() -> Path:
    build = subprocess.run(
        ["cargo", "build", "--quiet"],
        cwd=RUST_DIR,
        capture_output=True,
        text=True,
        check=False,
    )
    assert build.returncode == 0, f"cargo build failed:\n{build.stderr}"
    binary = RUST_DIR / "target" / "debug" / "token-offload-core"
    assert binary.is_file(), f"Expected Rust binary at {binary}"
    return binary


def _run_rust(rust_bin: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(rust_bin), *args],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )


def test_parity_example_csv_stats_cli(rust_bin: Path) -> None:
    plan_path = REPO_ROOT / "examples" / "csv-stats-cli" / "project-files" / "build-plan.md"
    py_order = [step.step_id for step in load_build_plan(plan_path).ordered_steps]

    proc = _run_rust(rust_bin, "parse", str(plan_path))
    assert proc.returncode == 0, proc.stderr
    rust_order = [line.strip() for line in proc.stdout.splitlines() if line.strip()]
    assert rust_order == py_order

    # Also verify passing the project directory works identically.
    dir_proc = _run_rust(rust_bin, "parse", str(REPO_ROOT / "examples" / "csv-stats-cli"))
    assert dir_proc.returncode == 0, dir_proc.stderr
    dir_order = [line.strip() for line in dir_proc.stdout.splitlines() if line.strip()]
    assert dir_order == py_order


@pytest.mark.parametrize(
    ("name", "plan_text"),
    [
        ("valid_fixture", VALID_BUILD_PLAN),
        (
            "plain_labels",
            """\
## Step: A1
ID: A1
Goal: Write notes
Target file(s): notes.md
Spec: Create a short markdown note.
Dependencies: []
Tier: prose
REVIEW: yes
""",
        ),
        (
            "tie_breaking_document_order",
            """\
## Step: S3
- **ID:** S3
- **Goal:** Independent later step listed first
- **Target file(s):** c.py
- **Spec:** Write c.py
- **Dependencies:** none
- **Tier:** daily

## Step: S1
- **ID:** S1
- **Goal:** Root step
- **Target file(s):** a.py
- **Spec:** Write a.py
- **Dependencies:** none
- **Tier:** daily

## Step: S2
- **ID:** S2
- **Goal:** Depends on S1
- **Target file(s):** b.py
- **Spec:** Write b.py
- **Dependencies:** S1
- **Tier:** daily
""",
        ),
    ],
)
def test_parity_valid_plans_identical_step_order(
    rust_bin: Path,
    tmp_path: Path,
    name: str,
    plan_text: str,
) -> None:
    plan_file = tmp_path / f"{name}.md"
    plan_file.write_text(plan_text, encoding="utf-8")

    py_order = [step.step_id for step in parse_build_plan(plan_text).ordered_steps]
    proc = _run_rust(rust_bin, "parse", str(plan_file))
    assert proc.returncode == 0, proc.stderr
    rust_order = [line.strip() for line in proc.stdout.splitlines() if line.strip()]
    assert rust_order == py_order


def _invalid_plan_cases() -> list[tuple[str, str, str]]:
    base_lines = [
        "## Step: S1",
        "- **ID:** S1",
        "- **Goal:** Do work",
        "- **Target file(s):** out.py",
        "- **Spec:** Implement out.py",
        "- **Dependencies:** none",
        "- **Tier:** daily",
    ]
    cases: list[tuple[str, str, str]] = []
    for field in ["ID", "Goal", "Target file(s)", "Spec", "Dependencies", "Tier"]:
        filtered = "\n".join(line for line in base_lines if f"**{field}:**" not in line) + "\n"
        cases.append((f"missing_{field}", filtered, field.lower()))

    base = "\n".join(base_lines) + "\n"
    for field, sample in [
        ("Goal", "Do work"),
        ("Target file(s)", "out.py"),
        ("Spec", "Implement out.py"),
        ("Tier", "daily"),
    ]:
        cases.append(
            (
                f"empty_{field}",
                base.replace(f"- **{field}:** {sample}", f"- **{field}:** "),
                "s1",
            )
        )

    cases.extend(
        [
            (
                "invalid_tier",
                VALID_BUILD_PLAN.replace("Tier:** daily", "Tier:** cheap", 1),
                "tier",
            ),
            (
                "duplicate_id",
                VALID_BUILD_PLAN.replace("## Step: S2", "## Step: S1").replace(
                    "- **ID:** S2", "- **ID:** S1"
                ),
                "duplicate",
            ),
            (
                "unknown_dependency",
                VALID_BUILD_PLAN.replace("Dependencies:** S1", "Dependencies:** S9"),
                "unknown",
            ),
            (
                "self_dependency",
                VALID_BUILD_PLAN.replace("Dependencies:** none", "Dependencies:** S1", 1),
                "cycle",
            ),
            (
                "cycle",
                """\
## Step: S1
- **ID:** S1
- **Goal:** First
- **Target file(s):** a.py
- **Spec:** Write a.py
- **Dependencies:** S2
- **Tier:** daily

## Step: S2
- **ID:** S2
- **Goal:** Second
- **Target file(s):** b.py
- **Spec:** Write b.py
- **Dependencies:** S1
- **Tier:** daily
""",
                "cycle",
            ),
            ("empty_plan", "# Just a title\n", "empty"),
            (
                "unsafe_abs_path",
                VALID_BUILD_PLAN.replace("hello.py", "/abs/path.py", 1),
                "unsafe",
            ),
            (
                "unsafe_parent_traversal",
                VALID_BUILD_PLAN.replace("hello.py", "../secret.py", 1),
                "unsafe",
            ),
            (
                "unsafe_nested_traversal",
                VALID_BUILD_PLAN.replace("hello.py", "foo/../../etc/passwd", 1),
                "unsafe",
            ),
            (
                "unsafe_windows_path",
                VALID_BUILD_PLAN.replace("hello.py", "C:\\Windows\\x.py", 1),
                "unsafe",
            ),
            (
                "id_heading_mismatch",
                VALID_BUILD_PLAN.replace("- **ID:** S1", "- **ID:** SX", 1),
                "id",
            ),
            (
                "invalid_review",
                VALID_BUILD_PLAN.replace("REVIEW:** true", "REVIEW:** maybe", 1),
                "review",
            ),
        ]
    )
    return cases


@pytest.mark.parametrize(("name", "plan_text", "expected_keyword"), _invalid_plan_cases())
def test_parity_invalid_plans_match_python_errors(
    rust_bin: Path,
    tmp_path: Path,
    name: str,
    plan_text: str,
    expected_keyword: str,
) -> None:
    plan_file = tmp_path / f"{name}.md"
    plan_file.write_text(plan_text, encoding="utf-8")

    with pytest.raises(PlanParseError) as exc_info:
        parse_build_plan(plan_text)
    assert expected_keyword in str(exc_info.value).lower()

    proc = _run_rust(rust_bin, "parse", str(plan_file))
    assert proc.returncode != 0, f"Rust unexpectedly succeeded on {name}: {proc.stdout}"
    assert expected_keyword in proc.stderr.lower(), (
        f"Rust stderr for {name} missing {expected_keyword!r}: {proc.stderr!r}"
    )


@pytest.mark.parametrize(
    ("jsonl_rel", "price_as"),
    [
        ("benchmarks/2026-12-23-local-v1/run1.jsonl", {}),
        (
            "benchmarks/2026-12-23-local-v1/run1.jsonl",
            {
                "heavy": "Qwen3-Coder-480B-A35B-Instruct",
                "daily": "Qwen3-Coder-30B-A3B-Instruct",
                "prose": "Kimi-K2-Instruct",
            },
        ),
        ("benchmarks/2026-12-23-local-v2/run1.jsonl", {}),
    ],
)
def test_parity_cost_reports_match_python_benchmarks(
    rust_bin: Path,
    jsonl_rel: str,
    price_as: dict[str, str],
) -> None:
    prices_path = REPO_ROOT / "prices.yaml"
    jsonl_path = REPO_ROOT / jsonl_rel

    prices = load_prices(prices_path)
    records = read_log(jsonl_path)
    py_report = format_cost_report(calculate_costs(records, prices, price_as or None))

    cmd = ["cost", str(jsonl_path), "--prices", str(prices_path)]
    for tier, model in price_as.items():
        cmd.extend(["--price-as", f"{tier}={model}"])
    proc = _run_rust(rust_bin, *cmd)
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == py_report.strip()


def test_parity_cost_synthetic_canonical_alias_local_unknown(
    rust_bin: Path,
    tmp_path: Path,
) -> None:
    prices_path = REPO_ROOT / "prices.yaml"
    jsonl_path = tmp_path / "synthetic.jsonl"
    records = [
        {
            "step_id": "S1",
            "tier": "heavy",
            "model": "Qwen3-Coder-480B-A35B-Instruct",
            "prompt_tokens": 1_000_000,
            "completion_tokens": 1_000_000,
            "latency_ms": 10,
            "status": "pass",
            "attempt": 1,
            "timestamp": "2026-12-25T18:00:00Z",
            "commit_sha": "6239a736fe7def64dc11e5653bd5d5ba1e0aad89",
        },
        {
            "step_id": "S2",
            "tier": "daily",
            "model": "qwen/qwen3-coder-30b-a3b-instruct",
            "prompt_tokens": 2_000_000,
            "completion_tokens": 500_000,
            "latency_ms": 10,
            "status": "pass",
            "attempt": 1,
            "timestamp": "2026-12-25T18:00:01Z",
        },
        {
            "step_id": "S3",
            "tier": "daily",
            "model": "ollama/qwen2.5-coder:7b",
            "prompt_tokens": 500_000,
            "completion_tokens": 250_000,
            "latency_ms": 10,
            "status": "pass",
            "attempt": 1,
            "timestamp": "2026-12-25T18:00:02Z",
        },
        {
            "step_id": "S4",
            "tier": "prose",
            "model": "totally-unknown-model",
            "prompt_tokens": 1_000,
            "completion_tokens": 1_000,
            "latency_ms": 10,
            "status": "pass",
            "attempt": 1,
            "timestamp": "2026-12-25T18:00:03Z",
        },
    ]
    jsonl_path.write_text(
        "\n".join(json.dumps(r) for r in records) + "\n",
        encoding="utf-8",
    )

    prices = load_prices(prices_path)
    py_report = format_cost_report(calculate_costs(read_log(jsonl_path), prices))
    proc = _run_rust(rust_bin, "cost", str(jsonl_path), "--prices", str(prices_path))
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == py_report.strip()

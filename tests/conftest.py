"""Shared fixtures and markdown samples for token-offload tests."""

from __future__ import annotations

from pathlib import Path

import pytest

VALID_BUILD_PLAN = """\
# Build plan

## Step: S1
- **ID:** S1
- **Goal:** Create a greeting module
- **Target file(s):** hello.py
- **Spec:** Write a function greet(name) that returns Hello, name.
- **Dependencies:** none
- **Tier:** daily

## Step: S2
- **ID:** S2
- **Goal:** Add a CLI wrapper
- **Target file(s):**
  - cli.py
- **Spec:** Import greet and print greet("world") when run as main.
  Keep the script short.
- **Dependencies:** S1
- **Tier:** heavy
- **REVIEW:** true
"""

VALID_END_STATE = """\
# End state

## Step: S1
- **Acceptance criteria:**
  - hello.py defines greet(name)
  - greet("Ada") returns Hello, Ada
- **Verification:** `python -c "from hello import greet; assert greet('Ada') == 'Hello, Ada'"`

## Step: S2
- **Acceptance criteria:**
  - cli.py prints a greeting when executed
- **Verification:**
```bash
python cli.py
```
"""

VALID_CONFIG = """\
tiers:
  heavy: Qwen3-Coder-480B-A35B-Instruct
  daily: Qwen3-Coder-30B-A3B-Instruct
  prose: Kimi-K2-Instruct
backend: openai
base_url: http://localhost:11434/v1
hf_base_url: https://router.huggingface.co/v1
"""


def write_project(
    root: Path,
    build_plan: str = VALID_BUILD_PLAN,
    end_state: str = VALID_END_STATE,
) -> Path:
    project_files = root / "project-files"
    project_files.mkdir(parents=True, exist_ok=True)
    (project_files / "build-plan.md").write_text(build_plan, encoding="utf-8")
    (project_files / "end-state.md").write_text(end_state, encoding="utf-8")
    return root


@pytest.fixture
def project_dir(tmp_path: Path) -> Path:
    return write_project(tmp_path / "proj")


@pytest.fixture
def config_path(tmp_path: Path) -> Path:
    path = tmp_path / "config.yaml"
    path.write_text(VALID_CONFIG, encoding="utf-8")
    return path


@pytest.fixture
def prices_path() -> Path:
    return Path(__file__).resolve().parent.parent / "prices.yaml"

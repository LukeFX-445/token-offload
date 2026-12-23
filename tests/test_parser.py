"""Plan and end-state parser tests."""

from __future__ import annotations

import re

import pytest

from tests.conftest import VALID_BUILD_PLAN, VALID_END_STATE
from token_offload.parser import PlanParseError, parse_build_plan, parse_end_state


def test_parse_valid_build_plan_fields_and_order() -> None:
    plan = parse_build_plan(VALID_BUILD_PLAN)
    assert [step.step_id for step in plan.steps] == ["S1", "S2"]
    s1 = plan.steps[0]
    assert s1.goal == "Create a greeting module"
    assert s1.target_files == ["hello.py"]
    assert "greet(name)" in s1.spec
    assert s1.dependencies == []
    assert s1.tier == "daily"
    assert s1.review is False
    s2 = plan.steps[1]
    assert s2.target_files == ["cli.py"]
    assert s2.dependencies == ["S1"]
    assert s2.tier == "heavy"
    assert s2.review is True
    assert "Keep the script short." in s2.spec


def test_parse_supports_unbolded_and_plain_field_labels() -> None:
    text = """\
## Step: A1
ID: A1
Goal: Write notes
Target file(s): notes.md
Spec: Create a short markdown note.
Dependencies: []
Tier: prose
REVIEW: yes
"""
    plan = parse_build_plan(text)
    step = plan.steps[0]
    assert step.step_id == "A1"
    assert step.dependencies == []
    assert step.review is True
    assert step.tier == "prose"


def test_parse_topological_sort_preserves_document_order_on_ties() -> None:
    text = """\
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
"""
    plan = parse_build_plan(text)
    assert [step.step_id for step in plan.ordered_steps] == ["S3", "S1", "S2"]


@pytest.mark.parametrize(
    "field",
    ["ID", "Goal", "Target file(s)", "Spec", "Dependencies", "Tier"],
)
def test_missing_required_field_names_step_and_field(field: str) -> None:
    lines = [
        "## Step: S1",
        "- **ID:** S1",
        "- **Goal:** Do work",
        "- **Target file(s):** out.py",
        "- **Spec:** Implement out.py",
        "- **Dependencies:** none",
        "- **Tier:** daily",
    ]
    filtered = [line for line in lines if f"**{field}:**" not in line]
    escaped = re.escape(field)
    with pytest.raises(PlanParseError, match=rf"S1.*{escaped}|{escaped}.*S1"):
        parse_build_plan("\n".join(filtered) + "\n")


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("Goal", ""),
        ("Spec", ""),
        ("Target file(s)", ""),
        ("Tier", ""),
    ],
)
def test_empty_required_field_is_rejected(field: str, value: str) -> None:
    text = """\
## Step: S1
- **ID:** S1
- **Goal:** Do work
- **Target file(s):** out.py
- **Spec:** Implement out.py
- **Dependencies:** none
- **Tier:** daily
"""
    text = text.replace(f"- **{field}:** Do work", f"- **{field}:** {value}")
    text = text.replace(f"- **{field}:** out.py", f"- **{field}:** {value}")
    text = text.replace(f"- **{field}:** Implement out.py", f"- **{field}:** {value}")
    text = text.replace(f"- **{field}:** daily", f"- **{field}:** {value}")
    with pytest.raises(PlanParseError, match="S1"):
        parse_build_plan(text)


def test_invalid_tier_is_rejected() -> None:
    text = VALID_BUILD_PLAN.replace("Tier:** daily", "Tier:** cheap", 1)
    with pytest.raises(PlanParseError, match="tier"):
        parse_build_plan(text)


def test_duplicate_ids_are_rejected() -> None:
    text = VALID_BUILD_PLAN.replace("## Step: S2", "## Step: S1").replace(
        "- **ID:** S2", "- **ID:** S1"
    )
    with pytest.raises(PlanParseError, match="[Dd]uplicate"):
        parse_build_plan(text)


def test_unknown_dependency_is_rejected() -> None:
    text = VALID_BUILD_PLAN.replace("Dependencies:** S1", "Dependencies:** S9")
    with pytest.raises(PlanParseError, match="unknown"):
        parse_build_plan(text)


def test_dependency_cycle_is_rejected() -> None:
    text = """\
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
"""
    with pytest.raises(PlanParseError, match="[Cc]ycle"):
        parse_build_plan(text)


def test_empty_plan_is_rejected() -> None:
    with pytest.raises(PlanParseError, match="[Ee]mpty"):
        parse_build_plan("# Just a title\n")


@pytest.mark.parametrize(
    "target",
    ["/abs/path.py", "../secret.py", "foo/../../etc/passwd", "C:\\\\Windows\\\\x.py"],
)
def test_unsafe_target_paths_are_rejected(target: str) -> None:
    text = VALID_BUILD_PLAN.replace("hello.py", target, 1)
    with pytest.raises(PlanParseError, match="[Uu]nsafe|[Pp]ath"):
        parse_build_plan(text)


def test_id_heading_mismatch_is_rejected() -> None:
    text = VALID_BUILD_PLAN.replace("- **ID:** S1", "- **ID:** SX", 1)
    with pytest.raises(PlanParseError, match="ID"):
        parse_build_plan(text)


def test_parse_end_state_acceptance_and_verification() -> None:
    end_state = parse_end_state(VALID_END_STATE)
    s1 = end_state.steps["S1"]
    assert "greet(name)" in s1.acceptance_criteria
    assert s1.verification is not None
    assert "from hello import greet" in s1.verification
    s2 = end_state.steps["S2"]
    assert s2.verification == "python cli.py"


def test_end_state_missing_acceptance_is_rejected() -> None:
    text = """\
## Step: S1
- **Verification:** `true`
"""
    with pytest.raises(PlanParseError, match="Acceptance"):
        parse_end_state(text)


def test_end_state_empty_is_rejected() -> None:
    with pytest.raises(PlanParseError, match="[Ee]mpty"):
        parse_end_state("# nothing\n")

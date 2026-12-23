"""Strict parsers for build-plan.md and end-state.md."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

VALID_TIERS = ("heavy", "daily", "prose")

_STEP_HEADING = re.compile(r"^##\s+Step:\s*(.+?)\s*$", re.IGNORECASE)
_PLAN_FIELD = re.compile(
    r"""^\s*(?:[-*]\s+)?
        (?:\*\*)?
        (?P<name>ID|Goal|Target\s+file\(s\)|Target\s+files|Spec|Dependencies|Tier|REVIEW)
        (?:\*\*)?
        \s*:\s*
        (?:\*\*)?
        \s*
        (?P<value>.*?)\s*$
    """,
    re.IGNORECASE | re.VERBOSE,
)
_END_FIELD = re.compile(
    r"""^\s*(?:[-*]\s+)?
        (?:\*\*)?
        (?P<name>Acceptance\s+criteria|Verification)
        (?:\*\*)?
        \s*:\s*
        (?:\*\*)?
        \s*
        (?P<value>.*?)\s*$
    """,
    re.IGNORECASE | re.VERBOSE,
)
_BULLET = re.compile(r"^\s*[-*]\s+(.*\S)\s*$")
_FENCE_OPEN = re.compile(r"^```")


class PlanParseError(ValueError):
    """Raised when a build plan or end-state document is invalid."""


@dataclass
class PlanStep:
    step_id: str
    goal: str
    target_files: list[str]
    spec: str
    dependencies: list[str]
    tier: str
    review: bool
    document_index: int


@dataclass
class BuildPlan:
    steps: list[PlanStep]
    ordered_steps: list[PlanStep] = field(default_factory=list)

    def __post_init__(self) -> None:
        if not self.ordered_steps:
            self.ordered_steps = topological_sort(self.steps)


@dataclass
class EndStateStep:
    step_id: str
    acceptance_criteria: str
    verification: str | None


@dataclass
class EndState:
    steps: dict[str, EndStateStep]


def is_safe_relative_path(path: str) -> bool:
    """Return True when path is a relative location without parent traversal."""
    raw = path.strip().strip("`").strip()
    if not raw:
        return False
    if raw.startswith(("/", "\\")):
        return False
    if re.match(r"^[A-Za-z]:[\\/]", raw):
        return False
    candidate = Path(raw)
    if candidate.is_absolute():
        return False
    parts = Path(raw.replace("\\", "/")).parts
    if any(part == ".." for part in parts):
        return False
    if ".." in raw.split("/"):
        return False
    return True


def _normalise_field_name(name: str) -> str:
    collapsed = re.sub(r"\s+", " ", name.strip().lower())
    aliases = {
        "id": "id",
        "goal": "goal",
        "target file(s)": "target_files",
        "target files": "target_files",
        "spec": "spec",
        "dependencies": "dependencies",
        "tier": "tier",
        "review": "review",
        "acceptance criteria": "acceptance_criteria",
        "verification": "verification",
    }
    return aliases[collapsed]


def _strip_wrapping(value: str) -> str:
    text = value.strip()
    if text.startswith("**") and text.endswith("**") and len(text) >= 4:
        text = text[2:-2].strip()
    return text


def _split_sections(text: str) -> list[tuple[str, list[str]]]:
    sections: list[tuple[str, list[str]]] = []
    current_id: str | None = None
    current_lines: list[str] = []
    for line in text.splitlines():
        match = _STEP_HEADING.match(line)
        if match:
            if current_id is not None:
                sections.append((current_id, current_lines))
            current_id = match.group(1).strip()
            current_lines = []
            continue
        if current_id is not None:
            current_lines.append(line)
    if current_id is not None:
        sections.append((current_id, current_lines))
    return sections


def _collect_fields(
    lines: list[str],
    field_re: re.Pattern[str],
) -> dict[str, list[str]]:
    fields: dict[str, list[str]] = {}
    current: str | None = None
    for line in lines:
        match = field_re.match(line)
        if match:
            current = _normalise_field_name(match.group("name"))
            value = _strip_wrapping(match.group("value"))
            fields.setdefault(current, [])
            if value:
                fields[current].append(value)
            continue
        if current is not None:
            fields[current].append(line)
    return fields


def _joined_text(chunks: list[str]) -> str:
    return "\n".join(chunks).strip()


def _parse_path_list(chunks: list[str], step_id: str) -> list[str]:
    paths: list[str] = []
    for chunk in chunks:
        for raw_line in chunk.splitlines() or [chunk]:
            line = raw_line.strip()
            if not line:
                continue
            bullet = _BULLET.match(raw_line)
            if bullet:
                line = bullet.group(1).strip()
            for part in line.split(","):
                item = part.strip().strip("`")
                if item:
                    paths.append(item)
    if not paths:
        raise PlanParseError(f"Step {step_id}: field Target file(s) is empty")
    for path in paths:
        if not is_safe_relative_path(path):
            raise PlanParseError(
                f"Step {step_id}: unsafe target path {path!r} "
                "(absolute paths and '..' traversal are not allowed)"
            )
    return paths


def _parse_dependencies(chunks: list[str], step_id: str) -> list[str]:
    text = _joined_text(chunks)
    if not chunks:
        raise PlanParseError(f"Step {step_id}: missing required field Dependencies")
    if text == "":
        raise PlanParseError(f"Step {step_id}: field Dependencies is empty")
    lowered = text.lower()
    if lowered in {"none", "[]", "n/a"}:
        return []
    items: list[str] = []
    for chunk in chunks:
        for raw_line in chunk.splitlines() or [chunk]:
            line = raw_line.strip()
            if not line:
                continue
            bullet = _BULLET.match(raw_line)
            if bullet:
                line = bullet.group(1).strip()
            if line.lower() in {"none", "[]"}:
                continue
            cleaned = line.strip("[]")
            for part in cleaned.split(","):
                item = part.strip()
                if item:
                    items.append(item)
    return items


def _parse_review(chunks: list[str] | None, step_id: str) -> bool:
    if not chunks:
        return False
    text = _joined_text(chunks).lower()
    if text in {"", "false", "no"}:
        return False
    if text in {"true", "yes"}:
        return True
    raise PlanParseError(f"Step {step_id}: field REVIEW must be true, yes, false, or no")


def _require_field(fields: dict[str, list[str]], key: str, label: str, step_id: str) -> list[str]:
    if key not in fields:
        raise PlanParseError(f"Step {step_id}: missing required field {label}")
    return fields[key]


def parse_build_plan(text: str) -> BuildPlan:
    sections = _split_sections(text)
    if not sections:
        raise PlanParseError("Empty plan: no '## Step: <ID>' sections found")

    steps: list[PlanStep] = []
    seen: dict[str, int] = {}
    for index, (heading_id, lines) in enumerate(sections):
        if not heading_id:
            raise PlanParseError("Empty plan: step heading is missing an ID")
        fields = _collect_fields(lines, _PLAN_FIELD)
        id_chunks = _require_field(fields, "id", "ID", heading_id)
        step_id = _joined_text(id_chunks)
        if not step_id:
            raise PlanParseError(f"Step {heading_id}: field ID is empty")
        if step_id != heading_id:
            raise PlanParseError(
                f"Step {heading_id}: field ID {step_id!r} does not match heading {heading_id!r}"
            )
        if step_id in seen:
            raise PlanParseError(f"Duplicate step ID {step_id}")
        seen[step_id] = index

        goal = _joined_text(_require_field(fields, "goal", "Goal", step_id))
        if not goal:
            raise PlanParseError(f"Step {step_id}: field Goal is empty")

        target_chunks = _require_field(fields, "target_files", "Target file(s)", step_id)
        if not _joined_text(target_chunks):
            raise PlanParseError(f"Step {step_id}: field Target file(s) is empty")
        target_files = _parse_path_list(target_chunks, step_id)

        spec = _joined_text(_require_field(fields, "spec", "Spec", step_id))
        if not spec:
            raise PlanParseError(f"Step {step_id}: field Spec is empty")

        if "dependencies" not in fields:
            raise PlanParseError(f"Step {step_id}: missing required field Dependencies")
        dependencies = _parse_dependencies(fields["dependencies"], step_id)

        tier = _joined_text(_require_field(fields, "tier", "Tier", step_id)).lower()
        if not tier:
            raise PlanParseError(f"Step {step_id}: field Tier is empty")
        if tier not in VALID_TIERS:
            raise PlanParseError(
                f"Step {step_id}: invalid tier {tier!r}; expected one of {', '.join(VALID_TIERS)}"
            )

        review = _parse_review(fields.get("review"), step_id)
        steps.append(
            PlanStep(
                step_id=step_id,
                goal=goal,
                target_files=target_files,
                spec=spec,
                dependencies=dependencies,
                tier=tier,
                review=review,
                document_index=index,
            )
        )

    known = {step.step_id for step in steps}
    for step in steps:
        for dep in step.dependencies:
            if dep not in known:
                raise PlanParseError(
                    f"Step {step.step_id}: unknown dependency {dep!r}"
                )

    ordered = topological_sort(steps)
    return BuildPlan(steps=steps, ordered_steps=ordered)


def topological_sort(steps: list[PlanStep]) -> list[PlanStep]:
    """Return a deterministic topological order, keeping document order on ties."""
    by_id = {step.step_id: step for step in steps}
    remaining = {step.step_id: set(step.dependencies) for step in steps}
    ordered: list[PlanStep] = []
    while remaining:
        ready = [
            by_id[step_id]
            for step_id, deps in remaining.items()
            if not deps
        ]
        if not ready:
            cycle_ids = ", ".join(sorted(remaining))
            raise PlanParseError(f"Dependency cycle detected among steps: {cycle_ids}")
        ready.sort(key=lambda step: step.document_index)
        chosen = ready[0]
        ordered.append(chosen)
        del remaining[chosen.step_id]
        for deps in remaining.values():
            deps.discard(chosen.step_id)
    return ordered


def _extract_verification(chunks: list[str], step_id: str) -> str | None:
    if not chunks:
        return None
    lines = []
    for chunk in chunks:
        lines.extend(chunk.splitlines() or [chunk])
    stripped_lines = [line.rstrip() for line in lines]
    text = "\n".join(stripped_lines).strip()
    if not text:
        return None

    fence_start = None
    fence_end = None
    for idx, line in enumerate(stripped_lines):
        if _FENCE_OPEN.match(line.strip()):
            if fence_start is None:
                fence_start = idx
            else:
                fence_end = idx
                break
    if fence_start is not None and fence_end is not None:
        body = "\n".join(stripped_lines[fence_start + 1 : fence_end]).strip()
        return body or None

    inline = text
    if inline.startswith("`") and inline.endswith("`") and inline.count("`") == 2:
        inline = inline[1:-1].strip()
    return inline or None


def parse_end_state(text: str) -> EndState:
    sections = _split_sections(text)
    if not sections:
        raise PlanParseError("Empty end-state: no '## Step: <ID>' sections found")

    steps: dict[str, EndStateStep] = {}
    for heading_id, lines in sections:
        if heading_id in steps:
            raise PlanParseError(f"Duplicate step ID {heading_id} in end-state")
        fields = _collect_fields(lines, _END_FIELD)
        if "acceptance_criteria" not in fields:
            raise PlanParseError(
                f"Step {heading_id}: missing required field Acceptance criteria"
            )
        criteria = _joined_text(fields["acceptance_criteria"])
        if not criteria:
            raise PlanParseError(
                f"Step {heading_id}: field Acceptance criteria is empty"
            )
        verification = None
        if "verification" in fields:
            verification = _extract_verification(fields["verification"], heading_id)
        steps[heading_id] = EndStateStep(
            step_id=heading_id,
            acceptance_criteria=criteria,
            verification=verification,
        )
    return EndState(steps=steps)


def load_build_plan(path: Path) -> BuildPlan:
    if not path.is_file():
        raise PlanParseError(f"Build plan not found: {path}")
    return parse_build_plan(path.read_text(encoding="utf-8"))


def load_end_state(path: Path) -> EndState:
    if not path.is_file():
        raise PlanParseError(f"End-state not found: {path}")
    return parse_end_state(path.read_text(encoding="utf-8"))

"""Execute a build plan against a configured backend."""

from __future__ import annotations

import json
import os
import re
import subprocess
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from token_offload.backends import Backend, BackendError, create_backend
from token_offload.config import RuntimeConfig
from token_offload.cost import append_log_record
from token_offload.parser import (
    EndState,
    PlanParseError,
    PlanStep,
    is_safe_relative_path,
    load_build_plan,
    load_end_state,
)

MAX_ATTEMPTS = 2
VERIFY_TIMEOUT_SECONDS = 60
VERIFICATION_ENV_ALLOWLIST = ("PATH", "HOME", "LANG", "SYSTEMROOT")
MAX_LOG_DETAIL_CHARS = 2000
_TRUNCATION_SUFFIX = "... [truncated]"
_SECRET_ENV_NAME = re.compile(r"(?:KEY|TOKEN|SECRET|PASSWORD)", re.IGNORECASE)
_MIN_REDACT_LENGTH = 4
_JSON_OBJECT = re.compile(r"\{.*\}", re.DOTALL)
_FENCE_FILE = re.compile(r"```file:([^\n]+)\n(.*?)```", re.DOTALL)
_HEADING_FILE = re.compile(
    r"###\s+File:\s*([^\n]+)\s*\n+```[^\n]*\n(.*?)```",
    re.DOTALL | re.IGNORECASE,
)


class ExecutorError(RuntimeError):
    """Raised when a run cannot start or a write violates output containment."""


@dataclass
class StepResult:
    step_id: str
    tier: str
    model: str
    tokens: int
    status: str
    detail: str = ""


@dataclass
class RunResult:
    dry_run: bool
    steps: dict[str, StepResult] = field(default_factory=dict)
    output_dir: Path | None = None


def parse_model_files(content: str) -> list[tuple[str, str]]:
    """Extract files from JSON or fenced markdown returned by a model."""
    text = content.strip()
    files = _parse_json_files(text)
    if files:
        return files
    files = _parse_fenced_files(text)
    if files:
        return files
    raise ExecutorError("Model response did not contain any output files")


def _parse_json_files(text: str) -> list[tuple[str, str]]:
    candidates = [text]
    match = _JSON_OBJECT.search(text)
    if match:
        candidates.append(match.group(0))
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    if fenced:
        candidates.append(fenced.group(1))
    for candidate in candidates:
        try:
            payload = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        if not isinstance(payload, dict) or "files" not in payload:
            continue
        raw_files = payload["files"]
        if not isinstance(raw_files, list) or not raw_files:
            continue
        parsed: list[tuple[str, str]] = []
        for item in raw_files:
            if not isinstance(item, dict):
                raise ExecutorError("JSON file entry must be an object")
            path = str(item.get("path") or "").strip()
            body = item.get("content")
            if not path or body is None:
                raise ExecutorError("JSON file entry missing path or content")
            parsed.append((path, str(body)))
        return parsed
    return []


def _parse_fenced_files(text: str) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    for match in _FENCE_FILE.finditer(text):
        found.append((match.group(1).strip(), match.group(2)))
    if found:
        return found
    for match in _HEADING_FILE.finditer(text):
        found.append((match.group(1).strip(), match.group(2)))
    return found


def _validate_project_files_root(project_dir: Path) -> Path:
    project_resolved = project_dir.resolve()
    project_files = project_resolved / "project-files"
    if project_files.is_symlink():
        raise ExecutorError(f"Refused symlinked project-files directory: {project_files}")
    return project_files


def _output_root(project_dir: Path) -> Path:
    project_resolved = project_dir.resolve()
    project_files = _validate_project_files_root(project_resolved)
    output_dir = project_files / "project-output"
    if output_dir.is_symlink():
        raise ExecutorError(f"Refused symlinked project-output directory: {output_dir}")
    resolved_output = output_dir.resolve()
    try:
        resolved_output.relative_to(project_resolved)
    except ValueError as exc:
        raise ExecutorError(
            f"Refused project-output directory outside project root: {resolved_output}"
        ) from exc
    return resolved_output


def _resolve_output_path(output_root: Path, relative: str) -> Path:
    if not is_safe_relative_path(relative):
        raise ExecutorError(
            f"Rejected unsafe output path {relative!r}: absolute paths and '..' are not allowed"
        )
    target = (output_root / relative).resolve()
    try:
        target.relative_to(output_root)
    except ValueError as exc:
        raise ExecutorError(
            f"Rejected output path {relative!r}: resolved location is outside project-output"
        ) from exc
    return target


def _write_files(output_root: Path, files: list[tuple[str, str]]) -> None:
    output_root.mkdir(parents=True, exist_ok=True)
    for relative, content in files:
        target = _resolve_output_path(output_root, relative)
        target.parent.mkdir(parents=True, exist_ok=True)
        resolved_parent = target.parent.resolve()
        try:
            resolved_parent.relative_to(output_root)
        except ValueError as exc:
            raise ExecutorError(
                f"Rejected output path {relative!r}: parent is outside project-output"
            ) from exc
        target.write_text(content, encoding="utf-8")


def _verification_env(
    output_root: Path,
    extra_vars: list[str] | tuple[str, ...] | None = None,
) -> dict[str, str]:
    env: dict[str, str] = {}
    allowed = list(VERIFICATION_ENV_ALLOWLIST)
    if extra_vars:
        allowed.extend(extra_vars)
    for name in allowed:
        if name in os.environ:
            env[name] = os.environ[name]
    resolved = str(output_root.resolve())
    existing = os.environ.get("PYTHONPATH", "")
    if existing:
        env["PYTHONPATH"] = resolved + os.pathsep + existing
    else:
        env["PYTHONPATH"] = resolved
    return env


def _redact_env_secrets(text: str) -> str:
    if not text:
        return text
    secrets = [
        value
        for name, value in os.environ.items()
        if _SECRET_ENV_NAME.search(name) and len(value) >= _MIN_REDACT_LENGTH
    ]
    redacted = text
    for secret in sorted(set(secrets), key=len, reverse=True):
        redacted = redacted.replace(secret, "[redacted]")
    return redacted


def _cap_detail(text: str, limit: int = MAX_LOG_DETAIL_CHARS) -> str:
    if len(text) <= limit:
        return text
    if limit <= len(_TRUNCATION_SUFFIX):
        return text[:limit]
    return text[: limit - len(_TRUNCATION_SUFFIX)] + _TRUNCATION_SUFFIX


def _sanitise_detail(text: str) -> str:
    return _cap_detail(_redact_env_secrets(text))


def _run_verification(
    command: str,
    output_root: Path,
    extra_env_vars: list[str] | tuple[str, ...] | None = None,
) -> tuple[bool, str]:
    output_root.mkdir(parents=True, exist_ok=True)
    try:
        completed = subprocess.run(
            command,
            shell=True,
            cwd=output_root,
            env=_verification_env(output_root, extra_env_vars),
            timeout=VERIFY_TIMEOUT_SECONDS,
            capture_output=True,
            text=True,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return False, f"verification timed out after {VERIFY_TIMEOUT_SECONDS}s"
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout or "").strip()
        return False, _sanitise_detail(f"verification exited {completed.returncode}: {detail}")
    return True, "verification passed"


def _build_messages(step: PlanStep, end_state: EndState) -> list[dict[str, str]]:
    end_step = end_state.steps.get(step.step_id)
    criteria = end_step.acceptance_criteria if end_step else "(no matching end-state section)"
    targets = ", ".join(step.target_files)
    user = (
        f"Implement build-plan step {step.step_id}.\n"
        f"Goal: {step.goal}\n"
        f"Target files: {targets}\n"
        f"Specification:\n{step.spec}\n\n"
        f"End-state acceptance criteria:\n{criteria}\n\n"
        "Return every target file. Use JSON of the form "
        '{"files": [{"path": "relative/path", "content": "..."}]} '
        "or fenced blocks starting with ```file:relative/path. "
        "Paths must be relative, with no leading slash and no '..'."
    )
    return [
        {
            "role": "system",
            "content": (
                "You write project files for a single build-plan step. "
                "Respond only with the requested files."
            ),
        },
        {"role": "user", "content": user},
    ]


def _print_dry_run(
    project_dir: Path,
    config: RuntimeConfig,
    steps: list[PlanStep],
    end_state: EndState,
) -> None:
    print("Dry-run step plan (zero network calls, zero files written)")
    print(
        f"{'ID':<6} {'tier':<8} {'model':<36} {'backend':<8} "
        f"{'base_url':<32} deps  targets  REVIEW  verification"
    )
    for step in steps:
        model = config.model_for_tier(step.tier)
        deps = ",".join(step.dependencies) if step.dependencies else "none"
        targets = ",".join(step.target_files)
        review = "yes" if step.review else "no"
        end_step = end_state.steps.get(step.step_id)
        verification = end_step.verification if end_step and end_step.verification else "-"
        print(
            f"{step.step_id:<6} {step.tier:<8} {model:<36} {config.backend:<8} "
            f"{config.active_base_url():<32} {deps}  {targets}  REVIEW={review}  {verification}"
        )
    print(f"Project: {project_dir}")


def _print_summary(results: list[StepResult]) -> None:
    print(f"{'step':<8} {'tier':<8} {'model':<36} {'tokens':>8} {'status'}")
    for item in results:
        print(
            f"{item.step_id:<8} {item.tier:<8} {item.model:<36} {item.tokens:>8} {item.status}"
        )


def _now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _git_commit_sha(project_path: Path) -> str | None:
    try:
        completed = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=project_path,
            timeout=2,
            capture_output=True,
            text=True,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if completed.returncode != 0:
        return None
    sha = completed.stdout.strip()
    return sha or None


def execute_run(
    project_dir: Path | str,
    config: RuntimeConfig,
    *,
    dry_run: bool = False,
    backend: Backend | None = None,
    log_path: Path | str | None = None,
) -> RunResult:
    project_path = Path(project_dir).resolve()
    project_files = _validate_project_files_root(project_path)
    plan_path = project_files / "build-plan.md"
    end_path = project_files / "end-state.md"
    plan = load_build_plan(plan_path)
    end_state = load_end_state(end_path)

    for step in plan.steps:
        if step.step_id not in end_state.steps:
            raise PlanParseError(
                f"Step {step.step_id}: missing matching section in end-state.md"
            )

    ordered = plan.ordered_steps
    if dry_run:
        _print_dry_run(project_path, config, ordered, end_state)
        return RunResult(dry_run=True)

    output_root = _output_root(project_path)
    log_file = (
        Path(log_path)
        if log_path is not None
        else project_path / "project-files" / "token-offload.jsonl"
    )
    active_backend = backend or create_backend(
        config.backend,
        base_url=config.base_url,
        hf_base_url=config.hf_base_url,
    )
    commit_sha = _git_commit_sha(project_path)
    temperature = getattr(active_backend, "temperature", None)
    max_tokens = getattr(active_backend, "max_tokens", None)
    digest_cache: dict[str, str | None] = {}

    def _digest_for(model_name: str) -> str | None:
        if model_name not in digest_cache:
            lookup = getattr(active_backend, "model_digest", None)
            digest_cache[model_name] = lookup(model_name) if callable(lookup) else None
        return digest_cache[model_name]

    def _run_metadata(model_name: str) -> dict[str, object]:
        return {
            "commit_sha": commit_sha,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "model_digest": _digest_for(model_name),
        }

    results: list[StepResult] = []
    result_map: dict[str, StepResult] = {}
    failed_or_blocked: set[str] = set()

    for step in ordered:
        model = config.model_for_tier(step.tier)
        blocked_deps = [dep for dep in step.dependencies if dep in failed_or_blocked]
        if blocked_deps:
            detail = f"blocked by failed dependencies: {', '.join(blocked_deps)}"
            append_log_record(
                log_file,
                {
                    "step_id": step.step_id,
                    "tier": step.tier,
                    "model": model,
                    "prompt_tokens": 0,
                    "completion_tokens": 0,
                    "latency_ms": 0,
                    "status": "fail",
                    "attempt": 0,
                    "timestamp": _now(),
                    **_run_metadata(model),
                    "error": "dependency failed",
                    "detail": detail,
                },
            )
            step_result = StepResult(step.step_id, step.tier, model, 0, "fail", detail)
            results.append(step_result)
            result_map[step.step_id] = step_result
            failed_or_blocked.add(step.step_id)
            continue

        tokens = 0
        last_detail = ""
        succeeded = False
        for attempt in range(1, MAX_ATTEMPTS + 1):
            prompt_tokens = 0
            completion_tokens = 0
            latency_ms = 0
            try:
                response = active_backend.complete(_build_messages(step, end_state), model=model)
                prompt_tokens = response.prompt_tokens
                completion_tokens = response.completion_tokens
                latency_ms = response.latency_ms
                tokens += prompt_tokens + completion_tokens
                files = parse_model_files(response.content)
                _write_files(output_root, files)
                end_step = end_state.steps[step.step_id]
                if end_step.verification:
                    ok, verify_detail = _run_verification(
                        end_step.verification,
                        output_root,
                        config.verification_env,
                    )
                    if not ok:
                        raise ExecutorError(verify_detail)
                succeeded = True
                status = "needs review" if step.review else "pass"
                append_log_record(
                    log_file,
                    {
                        "step_id": step.step_id,
                        "tier": step.tier,
                        "model": model,
                        "prompt_tokens": prompt_tokens,
                        "completion_tokens": completion_tokens,
                        "latency_ms": latency_ms,
                        "status": status,
                        "attempt": attempt,
                        "timestamp": _now(),
                        **_run_metadata(model),
                    },
                )
                last_detail = status
                break
            except (BackendError, ExecutorError, PlanParseError) as exc:
                last_detail = _sanitise_detail(str(exc))
                append_log_record(
                    log_file,
                    {
                        "step_id": step.step_id,
                        "tier": step.tier,
                        "model": model,
                        "prompt_tokens": prompt_tokens,
                        "completion_tokens": completion_tokens,
                        "latency_ms": latency_ms,
                        "status": "fail",
                        "attempt": attempt,
                        "timestamp": _now(),
                        **_run_metadata(model),
                        "error": type(exc).__name__,
                        "detail": last_detail,
                    },
                )

        if succeeded:
            status = "needs review" if step.review else "pass"
        else:
            status = "fail"
            failed_or_blocked.add(step.step_id)
        step_result = StepResult(step.step_id, step.tier, model, tokens, status, last_detail)
        results.append(step_result)
        result_map[step.step_id] = step_result

    _print_summary(results)
    return RunResult(dry_run=False, steps=result_map, output_dir=output_root)

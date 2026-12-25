"""Executor dry-run, live run, REVIEW, retry, and path safety tests."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from tests.conftest import write_project
from token_offload.backends import Backend, BackendResponse
from token_offload.config import load_runtime_config
from token_offload.cost import read_log
from token_offload.executor import ExecutorError, execute_run, parse_model_files


class ScriptedBackend(Backend):
    name = "scripted"

    def __init__(self, replies: list[str | Exception]) -> None:
        self.replies = list(replies)
        self.calls = 0

    def complete(self, messages: list[dict[str, str]], model: str) -> BackendResponse:
        self.calls += 1
        if not self.replies:
            raise AssertionError("unexpected extra backend call")
        item = self.replies.pop(0)
        if isinstance(item, Exception):
            raise item
        return BackendResponse(
            content=item,
            prompt_tokens=10,
            completion_tokens=5,
            latency_ms=3,
            model=model,
        )


def _json_files(*pairs: tuple[str, str]) -> str:
    return json.dumps({"files": [{"path": path, "content": content} for path, content in pairs]})


def test_parse_model_files_from_json_and_fences() -> None:
    json_files = parse_model_files(_json_files(("hello.py", "print(1)\n")))
    assert json_files == [("hello.py", "print(1)\n")]

    fenced = parse_model_files("```file:pkg/mod.py\nvalue = 1\n```\n")
    assert fenced == [("pkg/mod.py", "value = 1\n")]

    headed = parse_model_files("### File: notes.md\n```\nhello\n```\n")
    assert headed == [("notes.md", "hello\n")]


def test_dry_run_prints_plan_with_zero_network_and_writes(
    project_dir: Path,
    config_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def boom(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("network call during dry-run")

    monkeypatch.setattr(httpx.Client, "send", boom)
    monkeypatch.setattr(httpx, "post", boom)
    cfg = load_runtime_config(config_path=config_path)
    result = execute_run(project_dir, cfg, dry_run=True)
    captured = capsys.readouterr().out
    assert result.dry_run is True
    assert "S1" in captured
    assert "S2" in captured
    assert "daily" in captured
    assert "Qwen3-Coder-30B-A3B-Instruct" in captured
    assert "openai" in captured
    assert "http://localhost:11434/v1" in captured
    assert "hello.py" in captured
    assert "REVIEW" in captured or "review" in captured.lower()
    assert "python cli.py" in captured
    assert not (project_dir / "project-files" / "project-output").exists()
    assert not (project_dir / "project-files" / "token-offload.jsonl").exists()


def test_live_run_writes_files_and_summary(
    project_dir: Path,
    config_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    backend = ScriptedBackend(
        [
            _json_files(
                (
                    "hello.py",
                    "def greet(name):\n    return f'Hello, {name}'\n",
                )
            ),
            "```file:cli.py\nfrom hello import greet\nprint(greet('world'))\n```\n",
        ]
    )
    cfg = load_runtime_config(config_path=config_path)
    log_path = project_dir / "project-files" / "run.jsonl"
    result = execute_run(project_dir, cfg, backend=backend, log_path=log_path)
    output = project_dir / "project-files" / "project-output"
    assert (output / "hello.py").read_text(encoding="utf-8").startswith("def greet")
    assert (output / "cli.py").exists()
    captured = capsys.readouterr().out
    assert "step" in captured
    assert "tier" in captured
    assert "model" in captured
    assert "tokens" in captured
    assert "status" in captured
    assert "pass" in captured
    assert "needs review" in captured
    rows = read_log(log_path)
    statuses = {row["step_id"]: row["status"] for row in rows}
    assert statuses["S1"] == "pass"
    assert statuses["S2"] == "needs review"
    assert result.steps["S2"].status == "needs review"


def test_review_step_never_auto_accepted(
    tmp_path: Path, config_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    plan = """\
## Step: S1
- **ID:** S1
- **Goal:** Review me
- **Target file(s):** note.txt
- **Spec:** Write note.txt
- **Dependencies:** none
- **Tier:** prose
- **REVIEW:** yes
"""
    end_state = """\
## Step: S1
- **Acceptance criteria:**
  - note.txt exists
"""
    project = write_project(tmp_path / "review-proj", plan, end_state)
    backend = ScriptedBackend([_json_files(("note.txt", "ok\n"))])
    cfg = load_runtime_config(config_path=config_path)
    result = execute_run(
        project,
        cfg,
        backend=backend,
        log_path=project / "project-files" / "run.jsonl",
    )
    assert result.steps["S1"].status == "needs review"
    assert "needs review" in capsys.readouterr().out
    rows = read_log(project / "project-files" / "run.jsonl")
    assert rows[-1]["status"] == "needs review"


def test_executor_rejects_path_traversal_in_model_response(
    tmp_path: Path, config_path: Path
) -> None:
    plan = """\
## Step: S1
- **ID:** S1
- **Goal:** Stay inside output
- **Target file(s):** safe.py
- **Spec:** Write safe.py
- **Dependencies:** none
- **Tier:** daily
"""
    end_state = """\
## Step: S1
- **Acceptance criteria:**
  - safe.py exists
"""
    project = write_project(tmp_path / "trav", plan, end_state)
    backend = ScriptedBackend(
        [
            _json_files(("../escape.py", "bad\n")),
            _json_files(("../escape.py", "bad\n")),
        ]
    )
    cfg = load_runtime_config(config_path=config_path)
    result = execute_run(
        project,
        cfg,
        backend=backend,
        log_path=project / "project-files" / "run.jsonl",
    )
    assert result.steps["S1"].status == "fail"
    assert not (project / "project-files" / "escape.py").exists()
    assert not (project / "escape.py").exists()
    assert backend.calls == 2


def test_step_stops_after_two_failed_attempts(tmp_path: Path, config_path: Path) -> None:
    plan = """\
## Step: S1
- **ID:** S1
- **Goal:** Fail verification
- **Target file(s):** broken.py
- **Spec:** Write broken.py
- **Dependencies:** none
- **Tier:** daily
"""
    end_state = """\
## Step: S1
- **Acceptance criteria:**
  - verification must pass
- **Verification:** `python -c "raise SystemExit(1)"`
"""
    project = write_project(tmp_path / "retry", plan, end_state)
    backend = ScriptedBackend(
        [
            _json_files(("broken.py", "x = 1\n")),
            _json_files(("broken.py", "x = 2\n")),
            _json_files(("broken.py", "x = 3\n")),
        ]
    )
    cfg = load_runtime_config(config_path=config_path)
    result = execute_run(
        project,
        cfg,
        backend=backend,
        log_path=project / "project-files" / "run.jsonl",
    )
    assert backend.calls == 2
    assert result.steps["S1"].status == "fail"
    rows = read_log(project / "project-files" / "run.jsonl")
    assert [row["attempt"] for row in rows] == [1, 2]
    assert all(row["status"] == "fail" for row in rows)


def test_end_to_end_with_mocked_http(
    project_dir: Path, config_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    replies = [
        _json_files(("hello.py", "def greet(name):\n    return f'Hello, {name}'\n")),
        _json_files(("cli.py", "from hello import greet\nprint(greet('world'))\n")),
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        content = replies.pop(0)
        payload = {
            "choices": [{"message": {"content": content}}],
            "usage": {"prompt_tokens": 8, "completion_tokens": 4},
        }
        return httpx.Response(200, json=payload, request=request)

    transport = httpx.MockTransport(handler)
    original_client = httpx.Client

    def client_factory(*args: object, **kwargs: object) -> httpx.Client:
        kwargs["transport"] = transport
        return original_client(*args, **kwargs)

    monkeypatch.setattr(httpx, "Client", client_factory)
    cfg = load_runtime_config(config_path=config_path)
    result = execute_run(
        project_dir,
        cfg,
        log_path=project_dir / "project-files" / "run.jsonl",
    )
    assert result.steps["S1"].status == "pass"
    assert result.steps["S2"].status == "needs review"
    assert (project_dir / "project-files" / "project-output" / "hello.py").exists()


def test_refuses_symlinked_project_files_root(tmp_path: Path, config_path: Path) -> None:
    real_files = tmp_path / "elsewhere"
    real_files.mkdir()
    (real_files / "build-plan.md").write_text(
        "## Step: S1\n"
        "- **ID:** S1\n"
        "- **Goal:** Demo\n"
        "- **Target file(s):** a.py\n"
        "- **Spec:** Demo.\n"
        "- **Dependencies:** none\n"
        "- **Tier:** daily\n",
        encoding="utf-8",
    )
    (real_files / "end-state.md").write_text(
        "## Step: S1\n- **Acceptance criteria:**\n  - Exists\n",
        encoding="utf-8",
    )
    project = tmp_path / "proj"
    project.mkdir()
    (project / "project-files").symlink_to(real_files, target_is_directory=True)
    cfg = load_runtime_config(config_path=config_path)
    with pytest.raises(ExecutorError, match="symlinked project-files"):
        execute_run(project, cfg, backend=ScriptedBackend([]))


def test_refuses_symlinked_project_output_root(
    project_dir: Path, tmp_path: Path, config_path: Path
) -> None:
    outside = tmp_path / "outside-output"
    outside.mkdir()
    output_link = project_dir / "project-files" / "project-output"
    output_link.symlink_to(outside, target_is_directory=True)
    cfg = load_runtime_config(config_path=config_path)
    with pytest.raises(ExecutorError, match="symlinked project-output"):
        execute_run(project_dir, cfg, backend=ScriptedBackend([]))

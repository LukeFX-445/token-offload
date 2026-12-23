"""Verification subprocess cwd, PYTHONPATH, and package-module execution."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from tests.conftest import write_project
from token_offload.backends import Backend, BackendResponse
from token_offload.config import load_runtime_config
from token_offload.executor import _run_verification, execute_run


class ScriptedBackend(Backend):
    name = "scripted"

    def __init__(self, replies: list[str]) -> None:
        self.replies = list(replies)

    def complete(self, messages: list[dict[str, str]], model: str) -> BackendResponse:
        if not self.replies:
            raise AssertionError("unexpected extra backend call")
        return BackendResponse(
            content=self.replies.pop(0),
            prompt_tokens=10,
            completion_tokens=5,
            latency_ms=3,
            model=model,
        )


def _json_files(*pairs: tuple[str, str]) -> str:
    return json.dumps({"files": [{"path": path, "content": content} for path, content in pairs]})


def _output_root(tmp_path: Path) -> Path:
    root = tmp_path / "project-files" / "project-output"
    root.mkdir(parents=True, exist_ok=True)
    return root.resolve()


def test_verification_runs_with_cwd_equal_to_project_output(tmp_path: Path) -> None:
    output_root = _output_root(tmp_path)
    command = (
        'python3 -c "from pathlib import Path; import os; '
        "Path('cwd.txt').write_text(os.getcwd(), encoding='utf-8')\""
    )
    ok, detail = _run_verification(command, output_root)
    assert ok, detail
    recorded = Path((output_root / "cwd.txt").read_text(encoding="utf-8")).resolve()
    assert recorded == output_root


def test_verification_pythonpath_starts_with_project_output_when_unset(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("PYTHONPATH", raising=False)
    output_root = _output_root(tmp_path)
    command = (
        'python3 -c "import os; from pathlib import Path; '
        "Path('pythonpath.txt').write_text(os.environ.get('PYTHONPATH', ''), encoding='utf-8')\""
    )
    ok, detail = _run_verification(command, output_root)
    assert ok, detail
    pythonpath = (output_root / "pythonpath.txt").read_text(encoding="utf-8")
    assert pythonpath == str(output_root)


def test_verification_pythonpath_prepends_project_output_and_keeps_existing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    existing = str(tmp_path / "already-on-path")
    monkeypatch.setenv("PYTHONPATH", existing)
    output_root = _output_root(tmp_path)
    command = (
        'python3 -c "import os; from pathlib import Path; '
        "Path('pythonpath.txt').write_text(os.environ.get('PYTHONPATH', ''), encoding='utf-8')\""
    )
    ok, detail = _run_verification(command, output_root)
    assert ok, detail
    pythonpath = (output_root / "pythonpath.txt").read_text(encoding="utf-8")
    entries = pythonpath.split(os.pathsep)
    assert entries[0] == str(output_root)
    assert entries[1:] == [existing]


def test_package_module_with_absolute_import_passes_verification(
    tmp_path: Path, config_path: Path
) -> None:
    plan = """\
## Step: S1
- **ID:** S1
- **Goal:** Package CLI using an absolute import
- **Target file(s):** pkg/__init__.py, pkg/mod.py, pkg/cli.py
- **Spec:** Write a package whose CLI imports from pkg.mod.
- **Dependencies:** none
- **Tier:** daily
"""
    end_state = """\
## Step: S1
- **Acceptance criteria:**
  - The CLI is runnable as a module
- **Verification:** `python3 -m pkg.cli --help`
"""
    project = write_project(tmp_path / "pkg-proj", plan, end_state)
    backend = ScriptedBackend(
        [
            _json_files(
                ("pkg/__init__.py", ""),
                ("pkg/mod.py", "HELP_TEXT = 'pkg-cli-help'\n"),
                (
                    "pkg/cli.py",
                    "from pkg.mod import HELP_TEXT\n"
                    "import argparse\n"
                    "\n"
                    "def main(argv=None):\n"
                    "    parser = argparse.ArgumentParser(description=HELP_TEXT)\n"
                    "    parser.parse_args(argv)\n"
                    "    return 0\n"
                    "\n"
                    'if __name__ == "__main__":\n'
                    "    raise SystemExit(main())\n",
                ),
            )
        ]
    )
    cfg = load_runtime_config(config_path=config_path)
    result = execute_run(
        project,
        cfg,
        backend=backend,
        log_path=project / "project-files" / "run.jsonl",
    )
    assert result.steps["S1"].status == "pass"
    assert result.steps["S1"].detail == "pass"

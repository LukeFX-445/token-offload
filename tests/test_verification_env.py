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


def test_verification_drops_unlisted_env_vars_by_default(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-secret-value-12345")
    monkeypatch.setenv("MY_SECRET_TOKEN", "tok-test-value-67890")
    monkeypatch.setenv("CUSTOM_UNLISTED_VAR", "should-not-pass")
    output_root = _output_root(tmp_path)
    command = (
        'python3 -c "import json, os; from pathlib import Path; '
        "Path('env.json').write_text(json.dumps(dict(os.environ)), encoding='utf-8')\""
    )
    ok, detail = _run_verification(command, output_root)
    assert ok, detail
    seen = json.loads((output_root / "env.json").read_text(encoding="utf-8"))
    assert "OPENAI_API_KEY" not in seen
    assert "MY_SECRET_TOKEN" not in seen
    assert "CUSTOM_UNLISTED_VAR" not in seen
    assert "PYTHONPATH" in seen
    assert "PATH" in seen


def test_verification_env_config_passes_listed_vars_through(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CUSTOM_ALLOWED_VAR", "allowed-value")
    monkeypatch.setenv("CUSTOM_BLOCKED_VAR", "blocked-value")
    config_file = tmp_path / "config.yaml"
    config_file.write_text(
        "tiers:\n"
        "  daily: test-daily\n"
        "backend: openai\n"
        "verification_env:\n"
        "  - CUSTOM_ALLOWED_VAR\n",
        encoding="utf-8",
    )
    plan = """\
## Step: S1
- **ID:** S1
- **Goal:** Check verification_env passthrough
- **Target file(s):** check.py
- **Spec:** Write a trivial file.
- **Dependencies:** none
- **Tier:** daily
"""
    end_state = """\
## Step: S1
- **Acceptance criteria:**
  - Allowed var is present and blocked var is absent
- **Verification:**
  ```bash
  python3 -c "import os; assert os.environ.get('CUSTOM_ALLOWED_VAR') == 'allowed-value'"
  python3 -c "import os; assert 'CUSTOM_BLOCKED_VAR' not in os.environ"
  ```
"""
    project = write_project(tmp_path / "env-proj", plan, end_state)
    backend = ScriptedBackend([_json_files(("check.py", "ok = True\n"))])
    cfg = load_runtime_config(config_path=config_file)
    result = execute_run(
        project,
        cfg,
        backend=backend,
        log_path=project / "project-files" / "run.jsonl",
    )
    assert result.steps["S1"].status == "pass"


def test_verification_redacts_secret_env_values_in_failure_detail(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TEST_API_KEY", "super-secret-api-key-999")
    monkeypatch.setenv("SERVICE_AUTH_TOKEN", "bearer-token-xyz-888")
    monkeypatch.setenv("APP_CLIENT_SECRET", "client-secret-abc-777")
    monkeypatch.setenv("DB_USER_PASSWORD", "db-password-qwerty-666")
    output_root = _output_root(tmp_path)
    command = (
        'python3 -c "import sys; '
        "sys.stderr.write('leaked: super-secret-api-key-999 bearer-token-xyz-888 "
        "client-secret-abc-777 db-password-qwerty-666'); sys.exit(1)\""
    )
    ok, detail = _run_verification(command, output_root)
    assert not ok
    assert "super-secret-api-key-999" not in detail
    assert "bearer-token-xyz-888" not in detail
    assert "client-secret-abc-777" not in detail
    assert "db-password-qwerty-666" not in detail
    assert "[redacted]" in detail


def test_verification_caps_logged_failure_detail_at_2000_chars(
    tmp_path: Path, config_path: Path
) -> None:
    plan = """\
## Step: S1
- **ID:** S1
- **Goal:** Emit huge failure output
- **Target file(s):** noisy.py
- **Spec:** Write a trivial file.
- **Dependencies:** none
- **Tier:** daily
"""
    end_state = """\
## Step: S1
- **Acceptance criteria:**
  - Fails with verbose output
- **Verification:** `python3 -c "import sys; sys.stderr.write('X' * 5000); sys.exit(1)"`
"""
    project = write_project(tmp_path / "noisy-proj", plan, end_state)
    backend = ScriptedBackend(
        [_json_files(("noisy.py", "x = 1\n")), _json_files(("noisy.py", "x = 2\n"))]
    )
    cfg = load_runtime_config(config_path=config_path)
    log_file = project / "project-files" / "run.jsonl"
    result = execute_run(project, cfg, backend=backend, log_path=log_file)
    assert result.steps["S1"].status == "fail"
    assert len(result.steps["S1"].detail) <= 2000
    assert result.steps["S1"].detail.endswith("... [truncated]")
    rows = [json.loads(line) for line in log_file.read_text(encoding="utf-8").splitlines() if line]
    assert rows
    for row in rows:
        assert len(row["detail"]) <= 2000
        assert row["detail"].endswith("... [truncated]")

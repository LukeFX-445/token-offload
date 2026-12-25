---
name: token-offload
description: Use when planning or executing repository work with a high-capability architect model and smaller or local executor models, including build-plan.md, end-state.md, model tiers, REVIEW flags, and local Ollama overrides.
---

# token-offload

Split software delivery into a specification layer and an implementation layer so a high-capability model designs the work and configured tier models write the files.

## Overview

Use this skill in any repository. The architect writes plans and acceptance criteria. The executor implements those plans step by step. Implementation output always lands in `project-files/project-output/`.

## Three-layer architecture

### 1. Architect layer

A high-capability model acts as architect. It emits two documents and never emits implementation code directly:

- `project-files/build-plan.md`: atomic steps with goals, target files, specs, dependencies, and tiers
- `project-files/end-state.md`: concrete acceptance criteria and verification commands for each step

If the architect starts writing source files, tests, or patches, stop and convert that material into spec language in the two documents.

### 2. Orchestration prompt

An orchestration prompt hands the finished spec down to the executor. It points at `project-files/build-plan.md` and `project-files/end-state.md`, names the project directory, and instructs the executor to implement one step at a time without rewriting the plan.

Typical hand-off:

```text
Implement the project in <project-dir> using project-files/build-plan.md and
project-files/end-state.md. Execute steps in dependency order. Write files only
under project-files/project-output/. Do not invent extra steps. Do not change
the spec. Stop a step after 2 failed attempts.
```

The `token-offload` CLI can dry-run or execute the same documents:

```bash
uv run token-offload run <project-dir> --dry-run
uv run token-offload run <project-dir>
```

Copy `config.example.yaml` to `config.yaml` before a run. If `config.yaml` is missing, the CLI exits and prints `cp config.example.yaml config.yaml`. You can also pass `--config config.example.yaml` to use the example file directly.

### 3. Executor layer

The executor is an open-weight coder model or a local override configured per tier. For each step, the CLI sends only that step's specification and acceptance criteria from `build-plan.md` and `end-state.md` (files written by earlier steps are not attached to the prompt). Retries resend the same step prompt up to 2 attempts. Verification commands in `end-state.md` run with `shell=True`, `cwd=project-files/project-output/`, and a minimal allowlisted environment (`PATH`, `HOME`, `LANG`, `SYSTEMROOT`, and `PYTHONPATH` with `project-files/project-output/` prepended, plus any variable names configured under `verification_env` in `config.yaml`). Secret-looking environment values (`KEY|TOKEN|SECRET|PASSWORD`) are redacted in logged failure details, which are capped at 2,000 characters. The executor does not redesign the architecture.

Tiers are roles. Choose the model for each tier in `config.yaml`. Override a tier to a local model, for example `daily: local/my-model`, or pass `--tier-model daily=local/my-model` for a single run. If a step needs a tier with no model configured, the CLI raises an error asking you to set `tiers.<tier>` in `config.yaml` or pass `--tier-model`.

Refresh published prices for the models named in your config with `uv run token-offload prices --refresh`.

## Model tiers

Assign every step exactly one tier:

| Tier | Use for |
| --- | --- |
| `heavy` | Complex, multi-file, or cross-cutting work |
| `daily` | Routine implementation against a clear spec |
| `prose` | Docs, fixtures, and mechanical boilerplate |

Choose `heavy` when a mistake would spread across modules or when the step needs careful algorithmic judgement. Choose `daily` when the spec already names files, functions, and behaviour. Choose `prose` when the output is documentation, sample data, or repetitive scaffolding.

## Rules

1. Specs, not code, from the architect. The architect writes `build-plan.md` and `end-state.md` only.
2. Atomic, independently reviewable steps. Each step should have a small target-file set and a verification command that can pass or fail on its own.
3. `REVIEW` flags for numerically sensitive or high-risk steps. Set `REVIEW: true`. Those steps are never auto-accepted, even when verification passes. A human or architect must inspect them before the work is treated as finished.
4. Stop a step after 2 failed attempts. Do not keep retrying. Record the failure and do not start dependent steps.
5. Mandatory review-and-verification phase before calling the work finished. Run every verification command, inspect `REVIEW` steps, and confirm the output matches `end-state.md`. Passing a subset of steps is not completion.

## Markdown schema

### `project-files/build-plan.md`

Each step starts with a level-2 heading: `## Step: <ID>` (e.g. `## Step: S1`).

Inside each step section, include labelled fields (support `- **Field:** value`, `**Field:** value`, or `Field: value`, case-insensitive):

- ID: step identifier (e.g. S1)
- Goal: short description of what the step builds
- Target file(s): comma-separated or bulleted relative paths (no leading /, no ..)
- Spec: detailed specification (may span multiple lines until the next field or next `## Step:`)
- Dependencies: `none`, `[]`, or comma-separated step IDs (e.g. S1, S2). The Dependencies field MUST be present.
- Tier: strictly one of `heavy`, `daily`, or `prose`
- REVIEW (optional): `true` or `yes` (omitted or `false`/`no` otherwise)

### `project-files/end-state.md`

Each step has a matching level-2 heading: `## Step: <ID>` containing:

- Acceptance criteria: bulleted or multi-line criteria
- Verification (optional): a shell command (inline backticks or fenced code block) to run with cwd=`project-files/project-output/`

Every plan step ID must have a matching end-state section.

## Example step shape

```markdown
## Step: S1
- **ID:** S1
- **Goal:** Create the package scaffold
- **Target file(s):** pkg/__init__.py, pkg/core.py
- **Spec:** Write a zero-dependency package with a documented public function.
- **Dependencies:** none
- **Tier:** daily
```

```markdown
## Step: S1
- **Acceptance criteria:**
  - pkg/core.py exposes the public function named in the spec
- **Verification:** `python3 -c "from pkg.core import ready; assert ready()"`
```

## Completion check

Do not declare success until:

- every step in `build-plan.md` has been implemented or explicitly stopped after 2 failed attempts
- every verification command in `end-state.md` has been run from `project-files/project-output/`
- every `REVIEW` step has been inspected by a human or the architect
- generated files remain inside `project-files/project-output/`

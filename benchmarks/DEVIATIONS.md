# Benchmark Deviations Log

**Date:** 2026-12-23

This file records every change between local benchmark runs, missing diagnostic data, and scope limitations so results are read honestly.

## 1. S3 Spec Edit Bundled with Executor `PYTHONPATH` Change After v1

- **Commit:** `1217e0d3fe3c26e5a8cb27e7f2095883ae4de982` (merged to `feat/initial-build` as `0f412fd`, later renamed to `main`).
- **What changed together:**
  1. `examples/csv-stats-cli/project-files/build-plan.md` and `examples/csv-stats-cli/project-files/end-state.md` updated step `S3` from running `csv_stats/cli.py` as a script to running `python3 -m csv_stats.cli --help`.
  2. `src/token_offload/executor.py` updated verification execution to prepend the resolved `project-files/project-output/` path to `PYTHONPATH` (alongside the already-existing `cwd=project-files/project-output/`) and ensure the output directory exists before running verification.
- **Impact on interpretation:** Because both changes landed in the same commit between v1 and v2, v2 cannot separate the effect of the `S3` module-invocation fix from the `PYTHONPATH` change.
- **Missing v1 stderr:** The v1 JSONL logs (`benchmarks/2026-12-23-local-v1/run1.jsonl` to `run3.jsonl`) record verification failures as `AssertionError` without capturing subprocess stderr. No `ModuleNotFoundError` stderr string was captured in the v1 logs.

## 2. S5 and S6 Spec Edit After v2 With No v3 Benchmark

- **Commit:** `30241007f15d1d5435271f5e8823b8e83696a908` (merged to `main` as `c12b9fd`).
- **What changed:** Updated the `S5` (`USAGE.md`) and `S6` (`verify_cli.py`) specs in `examples/csv-stats-cli/project-files/build-plan.md` to use `python3 -m csv_stats.cli` instead of `python3 csv_stats/cli.py`.
- **Impact on interpretation:** No v3 benchmark run was executed after this edit. The current `examples/csv-stats-cli` spec on `main` therefore differs slightly from the exact spec executed in v2. (A single pre-release check run was executed at `c12b9fd`, which failed at `S2` before reaching `S5` or `S6`.)

## 3. Unsigned Commits

- All commits in this repository are unsigned (`git log --format=%G?` reports `N`). This is by choice and documented in `CONTRIBUTING.md`.

## 4. Scope Limitation: No Frontier-Only Baseline Yet

- All runs to date (v1, v2, and the single pre-release check at `c12b9fd`) are local trials using `qwen2.5-coder:7b` on a Linux CPU host.
- All 7 runs exited with status 1 and none reached `S6` (`verify_cli.py`).
- Any cloud dollar figures shown with `--price-as` are mechanical repricings of the local 7B model's token counts at example cloud rates, not measured savings.
- **Open item:** Frontier-only baseline vs offload route comparison has not been run yet.

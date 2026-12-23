# Local Ollama Benchmark: 2026-12-23

S3 verification command was broken (ran cli.py as a script, so the package was not importable). Kept as the record of a spec bug.

Note (2026-12-23): v1 JSONL logs record `AssertionError` without capturing subprocess stderr, so no `ModuleNotFoundError` stderr was captured in the logs. Commit `1217e0d` bundled the S3 spec edit with prepending `project-output` to `PYTHONPATH`. See `benchmarks/DEVIATIONS.md`.

Real end-to-end local trials of `examples/csv-stats-cli` against a local Ollama model on a Linux CPU host (3 consecutive runs, all exited 1 and none reached S6; zero paid API calls).

## Machine and Model

- **Host:** Linux CPU host, 8 CPU cores, 15 GiB RAM (8.6 GiB available before Run 1; 3.8 GiB available while loaded), 0 B swap.
- **Ollama:** v0.40.25 (`/usr/local/bin/ollama`), OpenAI-compatible endpoint `http://localhost:11434/v1`.
- **Model:** `qwen2.5-coder:7b` (official `Qwen/Qwen2.5-Coder-7B-Instruct-GGUF` Q4_K_M weights, 4.7 GB on disk, 5.2 GB resident in `ollama ps` with 4096 context, Apache 2.0).
- **Why this model:** Strongest dedicated coding model in the Ollama library that fits comfortably inside ~8 GB RAM without risking OOM under 0 B swap. Larger coding options (`qwen3-coder:30b` at ~19 GB, `qwen2.5-coder:14b` at ~9 GB weights plus KV cache) exceed the 8 GB budget.
- **Local config used (uncommitted `config.yaml`):**
  - `tiers.heavy: ollama/qwen2.5-coder:7b`
  - `tiers.daily: ollama/qwen2.5-coder:7b`
  - `tiers.prose: ollama/qwen2.5-coder:7b`
  - `backend: openai`
  - `base_url: http://localhost:11434/v1`

## Per-Run Summary Tables

### Run 1 (`run1.jsonl`, wall time 332.7s, exit code 1)

| Step | Tier | Model | Prompt tokens | Completion tokens | Total tokens | Latency (ms) | Attempts | Status |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | --- |
| S1 | daily | `ollama/qwen2.5-coder:7b` | 316 | 185 | 501 | 36000 | 1 | pass |
| S2 | heavy | `ollama/qwen2.5-coder:7b` | 1060 | 853 | 1913 | 179461 | 2 | needs review |
| S3 | daily | `ollama/qwen2.5-coder:7b` | 796 | 679 | 1475 | 115965 | 2 | fail |
| S4 | daily | `ollama/qwen2.5-coder:7b` | 0 | 0 | 0 | 0 | 0 | fail |
| S5 | prose | `ollama/qwen2.5-coder:7b` | 0 | 0 | 0 | 0 | 0 | fail |
| S6 | daily | `ollama/qwen2.5-coder:7b` | 0 | 0 | 0 | 0 | 0 | fail |

- **S6 `verify_cli.py`:** Did not run (blocked by failed dependency `S3`).
- **Step notes:** `S1` passed on attempt 1. `S2` failed attempt 1 (model response omitted output file blocks) and passed verification on attempt 2 (marked `needs review` due to `REVIEW: true`). `S3` failed attempt 1 (no output file blocks) and attempt 2 (verification `AssertionError`).

### Run 2 (`run2.jsonl`, wall time 247.6s, exit code 1)

| Step | Tier | Model | Prompt tokens | Completion tokens | Total tokens | Latency (ms) | Attempts | Status |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | --- |
| S1 | daily | `ollama/qwen2.5-coder:7b` | 632 | 378 | 1010 | 58719 | 2 | pass |
| S2 | heavy | `ollama/qwen2.5-coder:7b` | 530 | 369 | 899 | 68785 | 1 | needs review |
| S3 | daily | `ollama/qwen2.5-coder:7b` | 796 | 693 | 1489 | 118791 | 2 | fail |
| S4 | daily | `ollama/qwen2.5-coder:7b` | 0 | 0 | 0 | 0 | 0 | fail |
| S5 | prose | `ollama/qwen2.5-coder:7b` | 0 | 0 | 0 | 0 | 0 | fail |
| S6 | daily | `ollama/qwen2.5-coder:7b` | 0 | 0 | 0 | 0 | 0 | fail |

- **S6 `verify_cli.py`:** Did not run (blocked by failed dependency `S3`).
- **Step notes:** `S1` failed attempt 1 (`SyntaxError` in `csv_stats/loader.py`) and passed on attempt 2. `S2` passed verification on attempt 1 (marked `needs review`). `S3` failed attempt 1 (`SyntaxError`: unterminated string literal in `csv_stats/cli.py`) and attempt 2 (no output file blocks).

### Run 3 (`run3.jsonl`, wall time 213.1s, exit code 1)

| Step | Tier | Model | Prompt tokens | Completion tokens | Total tokens | Latency (ms) | Attempts | Status |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | --- |
| S1 | daily | `ollama/qwen2.5-coder:7b` | 316 | 167 | 483 | 26154 | 1 | pass |
| S2 | heavy | `ollama/qwen2.5-coder:7b` | 530 | 392 | 922 | 70733 | 1 | needs review |
| S3 | daily | `ollama/qwen2.5-coder:7b` | 796 | 732 | 1528 | 115006 | 2 | fail |
| S4 | daily | `ollama/qwen2.5-coder:7b` | 0 | 0 | 0 | 0 | 0 | fail |
| S5 | prose | `ollama/qwen2.5-coder:7b` | 0 | 0 | 0 | 0 | 0 | fail |
| S6 | daily | `ollama/qwen2.5-coder:7b` | 0 | 0 | 0 | 0 | 0 | fail |

- **S6 `verify_cli.py`:** Did not run (blocked by failed dependency `S3`).
- **Step notes:** `S1` passed on attempt 1. `S2` passed verification on attempt 1 (marked `needs review`). `S3` failed both attempts with verification `AssertionError`.

## Variance Observations

- **Completion rate:** `S1` passed 3/3 runs (1 to 2 attempts). `S2` passed verification and was flagged `needs review` 3/3 runs (1 to 2 attempts). `S3` failed 3/3 runs after 2 attempts, blocking `S4`, `S5`, and `S6` in all 3 runs.
- **Root causes of `S3` failure:**
  1. Formatting compliance: on 2 of 6 `S3` attempts (and 1 `S2` attempt), the 7B model did not emit the required `FILE:` output block format.
  2. Script-path import behaviour: `S3`'s verification runs `python3 csv_stats/cli.py --help`. When the generated `csv_stats/cli.py` imports `from csv_stats.loader import load_csv` without adjusting `sys.path`, direct script execution fails with `ModuleNotFoundError` (exit code 1), tripping `assert r.returncode == 0`. One `S3` attempt also produced a Python `SyntaxError`.
- **Token and latency variance:** Total tokens ranged from 2,933 (Run 3, 4 model calls) to 3,398 (Run 2, 5 calls) to 3,889 (Run 1, 5 calls). Wall time ranged from 213.1s (Run 3) to 247.6s (Run 2) to 332.7s (Run 1), with Run 1 including initial model cold-load into memory.

## Cost Reports

### Local ($0.00)

#### Run 1
```text
Cost report (USD per 1,000,000 tokens)
step     model                                          prompt   completion         cost  note
S1       ollama/qwen2.5-coder:7b                           316          185       0.0000  local/self-hosted estimate
S2       ollama/qwen2.5-coder:7b                           530          420       0.0000  local/self-hosted estimate
S2       ollama/qwen2.5-coder:7b                           530          433       0.0000  local/self-hosted estimate
S3       ollama/qwen2.5-coder:7b                           398          360       0.0000  local/self-hosted estimate
S3       ollama/qwen2.5-coder:7b                           398          319       0.0000  local/self-hosted estimate
S4       ollama/qwen2.5-coder:7b                             0            0       0.0000  local/self-hosted estimate
S5       ollama/qwen2.5-coder:7b                             0            0       0.0000  local/self-hosted estimate
S6       ollama/qwen2.5-coder:7b                             0            0       0.0000  local/self-hosted estimate
Total known cost: 0.0000 USD
```

#### Run 2
```text
Cost report (USD per 1,000,000 tokens)
step     model                                          prompt   completion         cost  note
S1       ollama/qwen2.5-coder:7b                           316          202       0.0000  local/self-hosted estimate
S1       ollama/qwen2.5-coder:7b                           316          176       0.0000  local/self-hosted estimate
S2       ollama/qwen2.5-coder:7b                           530          369       0.0000  local/self-hosted estimate
S3       ollama/qwen2.5-coder:7b                           398          349       0.0000  local/self-hosted estimate
S3       ollama/qwen2.5-coder:7b                           398          344       0.0000  local/self-hosted estimate
S4       ollama/qwen2.5-coder:7b                             0            0       0.0000  local/self-hosted estimate
S5       ollama/qwen2.5-coder:7b                             0            0       0.0000  local/self-hosted estimate
S6       ollama/qwen2.5-coder:7b                             0            0       0.0000  local/self-hosted estimate
Total known cost: 0.0000 USD
```

#### Run 3
```text
Cost report (USD per 1,000,000 tokens)
step     model                                          prompt   completion         cost  note
S1       ollama/qwen2.5-coder:7b                           316          167       0.0000  local/self-hosted estimate
S2       ollama/qwen2.5-coder:7b                           530          392       0.0000  local/self-hosted estimate
S3       ollama/qwen2.5-coder:7b                           398          370       0.0000  local/self-hosted estimate
S3       ollama/qwen2.5-coder:7b                           398          362       0.0000  local/self-hosted estimate
S4       ollama/qwen2.5-coder:7b                             0            0       0.0000  local/self-hosted estimate
S5       ollama/qwen2.5-coder:7b                             0            0       0.0000  local/self-hosted estimate
S6       ollama/qwen2.5-coder:7b                             0            0       0.0000  local/self-hosted estimate
Total known cost: 0.0000 USD
```

### Projected at Example Cloud Prices

Command:
```bash
uv run token-offload cost benchmarks/2026-12-23-local-v1/runN.jsonl \
  --price-as heavy=Qwen3-Coder-480B-A35B-Instruct \
  --price-as daily=Qwen3-Coder-30B-A3B-Instruct \
  --price-as prose=Kimi-K2-Instruct
```

#### Run 1
```text
Cost report (USD per 1,000,000 tokens)
step     model                                          prompt   completion         cost  note
S1       ollama/qwen2.5-coder:7b                           316          185       0.0002  priced as Qwen3-Coder-30B-A3B-Instruct
S2       ollama/qwen2.5-coder:7b                           530          420       0.0006  priced as Qwen3-Coder-480B-A35B-Instruct
S2       ollama/qwen2.5-coder:7b                           530          433       0.0006  priced as Qwen3-Coder-480B-A35B-Instruct
S3       ollama/qwen2.5-coder:7b                           398          360       0.0003  priced as Qwen3-Coder-30B-A3B-Instruct
S3       ollama/qwen2.5-coder:7b                           398          319       0.0003  priced as Qwen3-Coder-30B-A3B-Instruct
S4       ollama/qwen2.5-coder:7b                             0            0       0.0000  priced as Qwen3-Coder-30B-A3B-Instruct
S5       ollama/qwen2.5-coder:7b                             0            0       0.0000  priced as Kimi-K2-Instruct
S6       ollama/qwen2.5-coder:7b                             0            0       0.0000  priced as Qwen3-Coder-30B-A3B-Instruct
Total known cost: 0.0019 USD
```

#### Run 2
```text
Cost report (USD per 1,000,000 tokens)
step     model                                          prompt   completion         cost  note
S1       ollama/qwen2.5-coder:7b                           316          202       0.0002  priced as Qwen3-Coder-30B-A3B-Instruct
S1       ollama/qwen2.5-coder:7b                           316          176       0.0002  priced as Qwen3-Coder-30B-A3B-Instruct
S2       ollama/qwen2.5-coder:7b                           530          369       0.0005  priced as Qwen3-Coder-480B-A35B-Instruct
S3       ollama/qwen2.5-coder:7b                           398          349       0.0003  priced as Qwen3-Coder-30B-A3B-Instruct
S3       ollama/qwen2.5-coder:7b                           398          344       0.0003  priced as Qwen3-Coder-30B-A3B-Instruct
S4       ollama/qwen2.5-coder:7b                             0            0       0.0000  priced as Qwen3-Coder-30B-A3B-Instruct
S5       ollama/qwen2.5-coder:7b                             0            0       0.0000  priced as Kimi-K2-Instruct
S6       ollama/qwen2.5-coder:7b                             0            0       0.0000  priced as Qwen3-Coder-30B-A3B-Instruct
Total known cost: 0.0014 USD
```

#### Run 3
```text
Cost report (USD per 1,000,000 tokens)
step     model                                          prompt   completion         cost  note
S1       ollama/qwen2.5-coder:7b                           316          167       0.0001  priced as Qwen3-Coder-30B-A3B-Instruct
S2       ollama/qwen2.5-coder:7b                           530          392       0.0006  priced as Qwen3-Coder-480B-A35B-Instruct
S3       ollama/qwen2.5-coder:7b                           398          370       0.0003  priced as Qwen3-Coder-30B-A3B-Instruct
S3       ollama/qwen2.5-coder:7b                           398          362       0.0003  priced as Qwen3-Coder-30B-A3B-Instruct
S4       ollama/qwen2.5-coder:7b                             0            0       0.0000  priced as Qwen3-Coder-30B-A3B-Instruct
S5       ollama/qwen2.5-coder:7b                             0            0       0.0000  priced as Kimi-K2-Instruct
S6       ollama/qwen2.5-coder:7b                             0            0       0.0000  priced as Qwen3-Coder-30B-A3B-Instruct
Total known cost: 0.0013 USD
```

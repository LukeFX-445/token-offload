# Local Ollama Benchmark v2: 2026-12-23

Re-run of `examples/csv-stats-cli` after commit `1217e0d`, which bundled the S3 spec fix (S3 verification and spec now use `python3 -m csv_stats.cli --help`) with an executor update that prepends the resolved `project-files/project-output` directory to `PYTHONPATH` (alongside the already-existing `cwd=project-files/project-output`). Three consecutive runs against the same local Ollama model on a Linux CPU host (all exited 1 and none reached S6), zero paid API calls. See `benchmarks/DEVIATIONS.md`.

## Machine and Model

- **Host:** Linux CPU host, 8 CPU cores, 15 GiB RAM (8.6 GiB available before Run 1; about 3.6 to 3.8 GiB available with the model loaded), 0 B swap.
- **Ollama:** v0.40.25, OpenAI-compatible endpoint `http://localhost:11434/v1`.
- **Model:** `qwen2.5-coder:7b` (official `Qwen/Qwen2.5-Coder-7B-Instruct-GGUF` Q4_K_M weights, 4.7 GB on disk, Apache 2.0).
- **Local config used (uncommitted `config.yaml`):**
  - `tiers.heavy: ollama/qwen2.5-coder:7b`
  - `tiers.daily: ollama/qwen2.5-coder:7b`
  - `tiers.prose: ollama/qwen2.5-coder:7b`
  - `backend: openai`
  - `base_url: http://localhost:11434/v1`
- **Wall times:** Run 3 was timed directly. Runs 1 and 2 are estimated from file timestamps (accurate to about 1 s) because the timing line of the wrapper script failed.

## Per-Run Summary Tables

Tokens and latency are summed across attempts for each step.

### Run 1 (`run1.jsonl`, wall time about 225 s, exit code 1)

| Step | Tier | Model | Prompt tokens | Completion tokens | Total tokens | Latency (ms) | Attempts | Status |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | --- |
| S1 | daily | `ollama/qwen2.5-coder:7b` | 316 | 176 | 492 | 38532 | 1 | pass |
| S2 | heavy | `ollama/qwen2.5-coder:7b` | 530 | 475 | 1005 | 77704 | 1 | needs review |
| S3 | daily | `ollama/qwen2.5-coder:7b` | 804 | 649 | 1453 | 108636 | 2 | fail |
| S4 | daily | `ollama/qwen2.5-coder:7b` | 0 | 0 | 0 | 0 | 0 | fail |
| S5 | prose | `ollama/qwen2.5-coder:7b` | 0 | 0 | 0 | 0 | 0 | fail |
| S6 | daily | `ollama/qwen2.5-coder:7b` | 0 | 0 | 0 | 0 | 0 | fail |

- **S6 `verify_cli.py`:** Did not run (blocked by failed dependency `S3`).
- **Step notes:** `S1` passed on attempt 1. `S2` passed verification on attempt 1 (marked `needs review` due to `REVIEW: true`). `S3` failed both attempts because the model response did not contain any output files, so `csv_stats/cli.py` was never written and the fixed S3 verification never ran.

### Run 2 (`run2.jsonl`, wall time about 922 s, exit code 1)

| Step | Tier | Model | Prompt tokens | Completion tokens | Total tokens | Latency (ms) | Attempts | Status |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | --- |
| S1 | daily | `ollama/qwen2.5-coder:7b` | 316 | 183 | 499 | 34291 | 2 | pass |
| S2 | heavy | `ollama/qwen2.5-coder:7b` | 1060 | 807 | 1867 | 131955 | 2 | needs review |
| S3 | daily | `ollama/qwen2.5-coder:7b` | 804 | 680 | 1484 | 102837 | 2 | pass |
| S4 | daily | `ollama/qwen2.5-coder:7b` | 310 | 1099 | 1409 | 273817 | 2 | fail |
| S5 | prose | `ollama/qwen2.5-coder:7b` | 359 | 201 | 560 | 54244 | 1 | pass |
| S6 | daily | `ollama/qwen2.5-coder:7b` | 0 | 0 | 0 | 0 | 0 | fail |

- **S6 `verify_cli.py`:** Did not run (blocked by failed dependency `S4`).
- **Step notes:** `S1` attempt 1 failed with backend HTTP 500 (`prediction aborted, token repeat limit reached`) and passed on attempt 2. `S2` failed attempt 1 (no output file blocks) and passed on attempt 2 (marked `needs review`). `S3` failed attempt 1 (no output file blocks) and **passed on attempt 2**, the first time S3 passed in these local benchmarks. `S4` attempt 1 failed with an HTTP timeout (300 s limit), and attempt 2 failed because the response did not contain any output files. `S5` depends only on `S3`, so it ran and passed on attempt 1.

### Run 3 (`run3.jsonl`, wall time 229.2 s, exit code 1)

| Step | Tier | Model | Prompt tokens | Completion tokens | Total tokens | Latency (ms) | Attempts | Status |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | --- |
| S1 | daily | `ollama/qwen2.5-coder:7b` | 316 | 185 | 501 | 46146 | 1 | pass |
| S2 | heavy | `ollama/qwen2.5-coder:7b` | 1060 | 735 | 1795 | 182808 | 2 | fail |
| S3 | daily | `ollama/qwen2.5-coder:7b` | 0 | 0 | 0 | 0 | 0 | fail |
| S4 | daily | `ollama/qwen2.5-coder:7b` | 0 | 0 | 0 | 0 | 0 | fail |
| S5 | prose | `ollama/qwen2.5-coder:7b` | 0 | 0 | 0 | 0 | 0 | fail |
| S6 | daily | `ollama/qwen2.5-coder:7b` | 0 | 0 | 0 | 0 | 0 | fail |

- **S6 `verify_cli.py`:** Did not run (blocked by failed dependencies `S3`, `S4`, `S5`).
- **Step notes:** `S1` passed on attempt 1. `S2` failed both attempts because the response did not contain any output files, which blocked everything downstream.

## Variance Observations

- **Completion:** `S1` passed 3/3 runs. `S2` passed verification and was flagged `needs review` in 2/3 runs and failed in Run 3. `S3` passed in 1/3 runs (Run 2), failed in Run 1, and was blocked in Run 3. `S4` failed in Run 2 and was blocked in Runs 1 and 3. `S5` passed in Run 2 and was blocked otherwise. `S6` was blocked in all 3 runs, so `verify_cli.py` never ran.
- **Main failure mode:** the 7B model often replies without the required output file blocks ("Model response did not contain any output files"). This caused both `S3` failures in Run 1, the `S3` first attempt and `S2` first attempt in Run 2, the `S4` second attempt in Run 2, and both `S2` attempts in Run 3. Backend errors (HTTP 500 repeat limit, one 300 s timeout) also occurred in Run 2.
- **Compared with v1:** in v1, `S3` failed 3/3 runs, partly because its verification ran `csv_stats/cli.py` as a script. In v2, `S3` passed once, but the plan still never reached `S6` in any run. The remaining failures come from model output formatting and local backend errors rather than the S3 verification command.
- **Latent issue in Run 2 output:** the generated `csv_stats/cli.py` calls `load_csv` and then uses `data.columns` and `data[args.column]`, but `load_csv` returns `(headers, rows)`. `--help` does not exercise this path, so S3 verification passed, but the CLI would fail when run on a CSV. S6 would likely catch this if it ran.
- **Possible S6 spec issue:** the S6 spec still tells the model that `verify_cli.py` must run `python3 csv_stats/cli.py sample_data.csv --column score`, which launches the CLI as a script. The child process inherits `PYTHONPATH` with project-output first, so absolute `csv_stats` imports should resolve during executor verification, but a CLI using relative imports, or a run outside verification, could still fail. Not changed; flagged for review.
- **Tokens and wall time:** total tokens were 2,950 (Run 1), 5,819 (Run 2) and 2,296 (Run 3). Wall time ranged from about 225 s to about 922 s, with Run 2 lengthened by the 300 s S4 timeout and retries.

## Cost Reports

### Local ($0.00)

#### Run 1
```text
Cost report (USD per 1,000,000 tokens)
step     model                                          prompt   completion         cost  note
S1       ollama/qwen2.5-coder:7b                           316          176       0.0000  local/self-hosted estimate
S2       ollama/qwen2.5-coder:7b                           530          475       0.0000  local/self-hosted estimate
S3       ollama/qwen2.5-coder:7b                           402          338       0.0000  local/self-hosted estimate
S3       ollama/qwen2.5-coder:7b                           402          311       0.0000  local/self-hosted estimate
S4       ollama/qwen2.5-coder:7b                             0            0       0.0000  local/self-hosted estimate
S5       ollama/qwen2.5-coder:7b                             0            0       0.0000  local/self-hosted estimate
S6       ollama/qwen2.5-coder:7b                             0            0       0.0000  local/self-hosted estimate
Total known cost: 0.0000 USD
```

#### Run 2
```text
Cost report (USD per 1,000,000 tokens)
step     model                                          prompt   completion         cost  note
S1       ollama/qwen2.5-coder:7b                             0            0       0.0000  local/self-hosted estimate
S1       ollama/qwen2.5-coder:7b                           316          183       0.0000  local/self-hosted estimate
S2       ollama/qwen2.5-coder:7b                           530          451       0.0000  local/self-hosted estimate
S2       ollama/qwen2.5-coder:7b                           530          356       0.0000  local/self-hosted estimate
S3       ollama/qwen2.5-coder:7b                           402          341       0.0000  local/self-hosted estimate
S3       ollama/qwen2.5-coder:7b                           402          339       0.0000  local/self-hosted estimate
S4       ollama/qwen2.5-coder:7b                             0            0       0.0000  local/self-hosted estimate
S4       ollama/qwen2.5-coder:7b                           310         1099       0.0000  local/self-hosted estimate
S5       ollama/qwen2.5-coder:7b                           359          201       0.0000  local/self-hosted estimate
S6       ollama/qwen2.5-coder:7b                             0            0       0.0000  local/self-hosted estimate
Total known cost: 0.0000 USD
```

#### Run 3
```text
Cost report (USD per 1,000,000 tokens)
step     model                                          prompt   completion         cost  note
S1       ollama/qwen2.5-coder:7b                           316          185       0.0000  local/self-hosted estimate
S2       ollama/qwen2.5-coder:7b                           530          347       0.0000  local/self-hosted estimate
S2       ollama/qwen2.5-coder:7b                           530          388       0.0000  local/self-hosted estimate
S3       ollama/qwen2.5-coder:7b                             0            0       0.0000  local/self-hosted estimate
S4       ollama/qwen2.5-coder:7b                             0            0       0.0000  local/self-hosted estimate
S5       ollama/qwen2.5-coder:7b                             0            0       0.0000  local/self-hosted estimate
S6       ollama/qwen2.5-coder:7b                             0            0       0.0000  local/self-hosted estimate
Total known cost: 0.0000 USD
```

### Projected at Example Cloud Prices

Command:
```bash
uv run token-offload cost benchmarks/2026-12-23-local-v2/runN.jsonl \
  --price-as heavy=Qwen3-Coder-480B-A35B-Instruct \
  --price-as daily=Qwen3-Coder-30B-A3B-Instruct \
  --price-as prose=Kimi-K2-Instruct
```

#### Run 1
```text
Cost report (USD per 1,000,000 tokens)
step     model                                          prompt   completion         cost  note
S1       ollama/qwen2.5-coder:7b                           316          176       0.0002  priced as Qwen3-Coder-30B-A3B-Instruct
S2       ollama/qwen2.5-coder:7b                           530          475       0.0006  priced as Qwen3-Coder-480B-A35B-Instruct
S3       ollama/qwen2.5-coder:7b                           402          338       0.0003  priced as Qwen3-Coder-30B-A3B-Instruct
S3       ollama/qwen2.5-coder:7b                           402          311       0.0002  priced as Qwen3-Coder-30B-A3B-Instruct
S4       ollama/qwen2.5-coder:7b                             0            0       0.0000  priced as Qwen3-Coder-30B-A3B-Instruct
S5       ollama/qwen2.5-coder:7b                             0            0       0.0000  priced as Kimi-K2-Instruct
S6       ollama/qwen2.5-coder:7b                             0            0       0.0000  priced as Qwen3-Coder-30B-A3B-Instruct
Total known cost: 0.0013 USD
```

#### Run 2
```text
Cost report (USD per 1,000,000 tokens)
step     model                                          prompt   completion         cost  note
S1       ollama/qwen2.5-coder:7b                             0            0       0.0000  priced as Qwen3-Coder-30B-A3B-Instruct
S1       ollama/qwen2.5-coder:7b                           316          183       0.0002  priced as Qwen3-Coder-30B-A3B-Instruct
S2       ollama/qwen2.5-coder:7b                           530          451       0.0006  priced as Qwen3-Coder-480B-A35B-Instruct
S2       ollama/qwen2.5-coder:7b                           530          356       0.0005  priced as Qwen3-Coder-480B-A35B-Instruct
S3       ollama/qwen2.5-coder:7b                           402          341       0.0003  priced as Qwen3-Coder-30B-A3B-Instruct
S3       ollama/qwen2.5-coder:7b                           402          339       0.0003  priced as Qwen3-Coder-30B-A3B-Instruct
S4       ollama/qwen2.5-coder:7b                             0            0       0.0000  priced as Qwen3-Coder-30B-A3B-Instruct
S4       ollama/qwen2.5-coder:7b                           310         1099       0.0007  priced as Qwen3-Coder-30B-A3B-Instruct
S5       ollama/qwen2.5-coder:7b                           359          201       0.0006  priced as Kimi-K2-Instruct
S6       ollama/qwen2.5-coder:7b                             0            0       0.0000  priced as Qwen3-Coder-30B-A3B-Instruct
Total known cost: 0.0031 USD
```

#### Run 3
```text
Cost report (USD per 1,000,000 tokens)
step     model                                          prompt   completion         cost  note
S1       ollama/qwen2.5-coder:7b                           316          185       0.0002  priced as Qwen3-Coder-30B-A3B-Instruct
S2       ollama/qwen2.5-coder:7b                           530          347       0.0005  priced as Qwen3-Coder-480B-A35B-Instruct
S2       ollama/qwen2.5-coder:7b                           530          388       0.0005  priced as Qwen3-Coder-480B-A35B-Instruct
S3       ollama/qwen2.5-coder:7b                             0            0       0.0000  priced as Qwen3-Coder-30B-A3B-Instruct
S4       ollama/qwen2.5-coder:7b                             0            0       0.0000  priced as Qwen3-Coder-30B-A3B-Instruct
S5       ollama/qwen2.5-coder:7b                             0            0       0.0000  priced as Kimi-K2-Instruct
S6       ollama/qwen2.5-coder:7b                             0            0       0.0000  priced as Qwen3-Coder-30B-A3B-Instruct
Total known cost: 0.0012 USD
```

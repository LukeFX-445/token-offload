# token-offload

Route each `build-plan.md` step to a configured model tier, write generated files under `project-files/project-output/`, run verification commands, and record token usage in JSONL logs for cost reporting.

A high-capability architect model writes `project-files/build-plan.md` and `project-files/end-state.md`. Configured tier models then implement those specs step by step. See `skill/SKILL.md` for the three-layer workflow and `examples/csv-stats-cli/` for the worked example.

## Results so far

All runs recorded so far are **failed local trials** using `ollama/qwen2.5-coder:7b` on a Linux CPU host (8 CPU cores, 15 GiB RAM, 0 B swap). Across 7 runs total, every run exited with status `1` and **no run reached `S6`** (the end-to-end `verify_cli.py` check):

- **v1 (3 runs):** [`benchmarks/2026-12-23-local-v1/summary.md`](benchmarks/2026-12-23-local-v1/summary.md). `S1` passed 3/3, `S2` passed verification and was flagged `needs review` 3/3, and `S3` failed 3/3 (blocking `S4` to `S6`). Repriced at example cloud rates via `--price-as`: `$0.0019`, `$0.0014`, and `$0.0013` (local spend `$0.0000`).
- **v2 (3 runs):** [`benchmarks/2026-12-23-local-v2/summary.md`](benchmarks/2026-12-23-local-v2/summary.md). After commit `1217e0d` updated `S3` and prepended `project-output` to `PYTHONPATH`, Run 2 passed `S1`, `S3`, and `S5` (with `S2` `needs review`) before `S4` failed (blocking `S6`); Run 1 failed at `S3` and Run 3 failed at `S2`. Repriced via `--price-as`: `$0.0013`, `$0.0031`, and `$0.0012` (local spend `$0.0000`).
- **Pre-release check (1 run at `c12b9fd`):** exit `1`, wall time `216.2 s`; `S1` passed (`497` tokens), `S2` failed (attempt 1 raised `AttributeError` on `float(cell).isfinite()`; attempt 2 hit Ollama HTTP 500 `token repeat limit reached`), `S3` to `S6` blocked. Local spend `$0.0000`; repriced via `--price-as` `$0.0008`.

The projected cloud dollar figures above are a mechanical repricing of the local 7B model's token counts at example cloud rates in `prices.yaml`. They are **not** measured savings, and this repository does not claim that offloading saves money. See [`benchmarks/DEVIATIONS.md`](benchmarks/DEVIATIONS.md) for the full deviations log.

- **Next: frontier-only baseline vs offload route** (open item; not yet run).

## Prerequisites

- **Python:** `>=3.11`
- **uv:** [astral.sh/uv](https://docs.astral.sh/uv/) (for example `curl -LsSf https://astral.sh/uv/install.sh | sh`)
- **Ollama (for local runs):** [ollama.com](https://ollama.com/) with a pulled model, for example:

```bash
ollama pull qwen2.5-coder:7b
```

## Install

```bash
uv sync
```

## Configuration

Copy the example config before your first run (`config.yaml` is gitignored):

```bash
cp config.example.yaml config.yaml
```

`config.example.yaml` lists example cloud model names for the three role tiers (`heavy`, `daily`, `prose`) alongside `backend: openai` and `base_url: http://localhost:11434/v1`.

- **For local Ollama runs:** edit `config.yaml` and replace the tier models with `ollama/<model>`, for example:

```yaml
tiers:
  heavy: ollama/qwen2.5-coder:7b
  daily: ollama/qwen2.5-coder:7b
  prose: ollama/qwen2.5-coder:7b

backend: openai
base_url: http://localhost:11434/v1
hf_base_url: https://router.huggingface.co/v1
```

You can also override one tier for a single run without editing `config.yaml`:

```bash
uv run token-offload run examples/csv-stats-cli --tier-model daily=ollama/qwen2.5-coder:7b --dry-run
```

If a step needs a tier with no model set, the CLI exits with status `1` and prints instructions to set `tiers.<tier>` in `config.yaml` or pass `--tier-model`.

### Backends, prefixes, and API keys

- **Precedence:** CLI flags override environment variables (`TOKEN_OFFLOAD_BACKEND`, `TOKEN_OFFLOAD_BASE_URL`), which override `config.yaml`, which override built-in defaults (`openai` and `http://localhost:11434/v1`).
- **Local prefixes:** `prices.yaml` defines `local_prefixes` (`ollama/`, `local/`). `OpenAICompatibleBackend` strips any matching prefix from the outbound `/chat/completions` request payload while preserving the full name in JSONL logs so local models are costed at `$0.0000`.
- **`OPENAI_API_KEY`:** optional for local Ollama servers (not required against `http://localhost:11434/v1`). When set, `OpenAICompatibleBackend` sends `Authorization: Bearer $OPENAI_API_KEY`, which is required for remote OpenAI-compatible APIs.
- **`HF_TOKEN` / `HUGGINGFACEHUB_API_TOKEN`:** required only when `--backend hf` (or `backend: hf`) is used. Never commit API keys.

### Pricing snapshot

`prices.yaml` is a dated snapshot of published cloud API prices (USD per 1,000,000 tokens, last checked `2026-12-23`), model aliases, and `local_prefixes`. Refresh prices for models currently listed in `config.yaml`:

```bash
uv run token-offload prices --refresh
```

Optional `--config` and `--prices` flags point at alternate files. Unmatched models are left unchanged and reported as warnings on stderr.

## CLI Usage

### Dry-run (zero network calls, zero files written)

```bash
uv run token-offload run examples/csv-stats-cli --backend openai --base-url http://localhost:11434/v1 --dry-run
```

If `config.yaml` does not exist yet, the command exits `1` and prints `cp config.example.yaml config.yaml`. To inspect the ordered step plan directly with the example config:

```bash
uv run token-offload run examples/csv-stats-cli --config config.example.yaml --backend openai --base-url http://localhost:11434/v1 --dry-run
```

### Live run and JSONL logging

```bash
uv run token-offload run examples/csv-stats-cli --backend openai --base-url http://localhost:11434/v1 --log run.jsonl
```

- **Default `--log` path:** if `--log` is omitted, records are written to `<project_dir>/project-files/token-offload.jsonl`.
- **Append mode:** `token-offload` appends to the JSONL log file. Remove or rotate an existing log file (and clear `project-files/project-output/`) before starting a fresh benchmark run so previous attempts are not mixed in.
- **Logged metadata:** each JSONL record includes token counts, latency, status, attempt, timestamp, plus run metadata fields (`commit_sha`, `temperature`, `max_tokens`, `model_digest`). `model_digest` is populated best-effort from Ollama's `/api/tags` endpoint for `ollama/` models during live runs and is `null` otherwise.

### Cost reports and `--price-as`

Print a cost report from a JSONL log:

```bash
uv run token-offload cost examples/csv-stats-cli/project-files/token-offload.jsonl
```

Reprice local token counts at alternate models using repeatable `--price-as tier=model` flags (valid tiers: `heavy`, `daily`, `prose`):

```bash
uv run token-offload cost run.jsonl \
  --price-as heavy=Qwen3-Coder-480B-A35B-Instruct \
  --price-as daily=Qwen3-Coder-30B-A3B-Instruct \
  --price-as prose=Kimi-K2-Instruct
```

`--price-as` keeps the logged model name in the table and annotates each overridden row with `priced as <model>`. This reprices logged token counts only and does not measure what another model would have produced.

### Exit codes

- `0`: command succeeded (`run --dry-run`, `run` with no failed steps including `needs review` steps, `cost`, or `prices --refresh`).
- `1`: runtime or configuration error (missing `config.yaml`, invalid config/plan/log, missing `--refresh` on `prices`, or a live `run` where one or more steps ended with status `fail`).
- `2`: CLI argument parsing error from `argparse`.

## Reproducing a Local Benchmark Run

From a fresh clone with Ollama running and `qwen2.5-coder:7b` pulled:

```bash
uv sync
cp config.example.yaml config.yaml
cat <<'EOF' > config.yaml
tiers:
  heavy: ollama/qwen2.5-coder:7b
  daily: ollama/qwen2.5-coder:7b
  prose: ollama/qwen2.5-coder:7b

backend: openai
base_url: http://localhost:11434/v1
hf_base_url: https://router.huggingface.co/v1
EOF

# Inspect the ordered plan first (no network calls)
uv run token-offload run examples/csv-stats-cli --backend openai --base-url http://localhost:11434/v1 --dry-run

# Clear previous output and log before each live run
rm -rf examples/csv-stats-cli/project-files/project-output /tmp/csv-stats-run1.jsonl

# Execute one live run
uv run token-offload run examples/csv-stats-cli \
  --backend openai \
  --base-url http://localhost:11434/v1 \
  --log /tmp/csv-stats-run1.jsonl

# Local cost report ($0.0000) and repriced cloud report
uv run token-offload cost /tmp/csv-stats-run1.jsonl
uv run token-offload cost /tmp/csv-stats-run1.jsonl \
  --price-as heavy=Qwen3-Coder-480B-A35B-Instruct \
  --price-as daily=Qwen3-Coder-30B-A3B-Instruct \
  --price-as prose=Kimi-K2-Instruct
```

## Installing `skill/SKILL.md`

`skill/SKILL.md` documents the three-layer workflow for coding agents. Copy it into your agent's skills directory, for example:

```bash
mkdir -p ~/.claude/skills/token-offload
cp skill/SKILL.md ~/.claude/skills/token-offload/SKILL.md
```

(Or place it under your preferred agent's skills folder such as `~/.cursor/skills/token-offload/SKILL.md`.)

## Security Note on Verification Commands

Verification commands in `project-files/end-state.md` execute via `subprocess.run(..., shell=True)` with `cwd` set to `project-files/project-output/` and a **minimal allowlisted environment** (`PATH`, `HOME`, `LANG`, `SYSTEMROOT`, and `PYTHONPATH` with `project-files/project-output/` prepended, plus any variable names you explicitly list under `verification_env` in `config.yaml`). Values of parent environment variables whose names match `KEY|TOKEN|SECRET|PASSWORD` (length >= 4) are redacted as `[redacted]` in logged failure details, and logged details are capped at 2,000 characters. Verification commands still execute as the current user, so inspect untrusted plans before running them. See [`SECURITY.md`](SECURITY.md) for details.

## Windows Note

The example build plan and verification commands in `examples/csv-stats-cli/` invoke `python3`. On Windows, `python3` may not be on `PATH` or may point to the Microsoft Store alias; use `python` or `py -3` in custom plans, or run inside WSL. Inside Python verification snippets, `sys.executable` is used for child subprocesses so the active interpreter is preserved.

## Development Checks

```bash
uv sync --frozen
uv run ruff check .
uv run pytest
uv run pre-commit run --all-files
gitleaks git . --redact
```

## Rust (experimental)

`rust/` contains an experimental Cargo crate (`token-offload-core`) that ports the core parsing and costing logic to stable Rust with minimal dependencies (`serde`, `serde_yaml`, `serde_json`, `thiserror`):

- **Ported:** `build-plan.md` parser and error cases, dependency validation and deterministic topological sort, `prices.yaml` cost calculation (including `local_prefixes` and `--price-as`), and a small CLI (`parse <plan>` and `cost <jsonl>`).
- **Not ported:** no step executor, no model backends, and no `prices --refresh`.

```bash
cd rust
cargo fmt --check
cargo clippy --all-targets -- -D warnings
cargo test

# CLI smoke commands
cargo run -- parse ../examples/csv-stats-cli/project-files/build-plan.md
cargo run -- cost ../benchmarks/2026-12-23-local-v1/run1.jsonl --prices ../prices.yaml
```

Parity tests in `tests/test_rust_parity.py` run both the Rust and Python implementations against `examples/csv-stats-cli`, the Python parser fixtures, and benchmark JSONL logs to confirm identical step order, errors, and cost reports.

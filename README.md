# token-offload

Route each `build-plan.md` step to a configured model tier, write generated files under `project-files/project-output/`, and record token usage for cost reports.

A high-capability architect model writes `project-files/build-plan.md` and `project-files/end-state.md`. Cost-efficient executor models then implement those specs step by step. See `skill/SKILL.md` for the three-layer workflow and the dogfood plan in `examples/csv-stats-cli/`.

## Install

```bash
uv sync
```

## Configuration

Copy the example file and edit it before the first run:

```bash
cp config.example.yaml config.yaml
```

`config.yaml` is gitignored. The tiers `heavy`, `daily`, and `prose` are roles only. Choose a model for each tier in `config.yaml`, or pass `--tier-model daily=<model>` for a single run. If a step needs a tier with no model set, the CLI raises a clear error asking you to set `tiers.<tier>` in `config.yaml` or pass `--tier-model`.

`config.yaml` also sets the backend (`openai` or `hf`) and the base URLs. CLI flags override environment variables, which override the file, which override built-in backend defaults.

You can point a tier at a local model, for example `daily: local/my-model`.

`prices.yaml` lists published cloud prices in USD per 1,000,000 tokens, model-name aliases, and local prefixes such as `ollama/` and `local/`. Local models are costed at 0.00 external API spend. The cost command uses this file unless `--prices` is set.

Refresh prices for the models currently named in `config.yaml`:

```bash
uv run token-offload prices --refresh
```

Optional `--config` and `--prices` flags point at alternate files. Unmatched configured models are left unchanged and listed as warnings.

Hugging Face calls read the API key only from `HF_TOKEN` or `HUGGINGFACEHUB_API_TOKEN`. Never commit those values.

## CLI examples

Dry-run the example project against a local OpenAI-compatible server. This prints the ordered plan and makes no network calls:

```bash
uv run token-offload run examples/csv-stats-cli --backend openai --base-url http://localhost:11434/v1 --dry-run
```

Until `config.yaml` exists, that command fails and prints `cp config.example.yaml config.yaml`. To inspect the plan with the example models without copying the file:

```bash
uv run token-offload run examples/csv-stats-cli --config config.example.yaml --backend openai --base-url http://localhost:11434/v1 --dry-run
```

Live run of the same project:

```bash
uv run token-offload run examples/csv-stats-cli --backend openai --base-url http://localhost:11434/v1
```

Print a cost report from a JSONL run log:

```bash
uv run token-offload cost examples/csv-stats-cli/project-files/token-offload.jsonl
```

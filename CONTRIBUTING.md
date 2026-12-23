# Contributing

Thank you for contributing to token-offload. Keep changes focused, tested, and free of secrets.

## Branches

Create a topic branch from the default branch. Use a short descriptive name, for example `feat/csv-example` or `fix/cost-report`. Open a pull request when the change is ready for review.

## Commits

Commits in this repository are unsigned by choice. Contributors are not required to GPG- or SSH-sign commits.

## Setup

Install dependencies with [uv](https://docs.astral.sh/uv/):

```bash
uv sync
cp config.example.yaml config.yaml
```

`config.yaml` is gitignored. Copy `config.example.yaml` and pick your own model for each tier (`heavy`, `daily`, `prose`). Those names are roles only. If a step needs a tier with no model, the CLI tells you to set it in `config.yaml` or pass `--tier-model tier=<model>`.

To refresh published prices for the models in your config:

```bash
uv run token-offload prices --refresh
```

## Checks

Run the linter and tests before you push:

```bash
uv run ruff check .
uv run pytest
```

Install the local pre-commit hooks so `ruff` and `gitleaks` run before each commit:

```bash
uv run pre-commit install
uv run pre-commit run --all-files
```

Run `gitleaks` across the full git history before opening a PR:

```bash
gitleaks git . --redact
```

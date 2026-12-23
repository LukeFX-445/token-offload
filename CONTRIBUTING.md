# Contributing

Thank you for contributing to token-offload. Keep changes focused, tested, and free of secrets.

## Branches

Create a topic branch from the default branch. Use a short descriptive name, for example `feat/csv-example` or `fix/cost-report`. Open a pull request when the change is ready for review.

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

`gitleaks` must pass. Never commit secrets, API keys, tokens, or `.env` files. If a secret is exposed, rotate it and remove it from history.

## Tests

Mock all network calls in tests. Unit tests must not contact Hugging Face, OpenAI-compatible servers, or any other remote API.

## Pull requests

Describe why the change is needed, how to verify it, and any follow-up work. Keep the pull request small enough to review in one sitting.

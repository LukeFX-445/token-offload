# token-offload

Route each `build-plan.md` step to a configured model tier, write generated files
under `project-files/project-output/`, and record token usage for cost reports.

```bash
uv sync
uv run token-offload run ./my-project --dry-run
uv run token-offload cost project-files/token-offload.jsonl
```

Backend and base URL precedence is CLI flag, then `TOKEN_OFFLOAD_BACKEND` /
`TOKEN_OFFLOAD_BASE_URL`, then `config.yaml`, then built-in defaults.
Hugging Face calls read the API key only from `HF_TOKEN` or
`HUGGINGFACEHUB_API_TOKEN`.

# Security Policy

## Project Status

`token-offload` is an early-stage project (v0.1.0). Security fixes are applied on the `main` branch.

## Execution Model and Environment Exposure

- **Verification commands run with `shell=True` in an allowlisted environment:** Every verification command in `project-files/end-state.md` is executed via `subprocess.run(..., shell=True, cwd=output_root, env=...)` with a minimal allowlisted environment containing only `PATH`, `HOME`, `LANG`, `SYSTEMROOT` (when set in the parent process), and `PYTHONPATH` (with `project-files/project-output/` prepended), plus any variable names explicitly listed under `verification_env` in `config.yaml`. Unrelated parent environment variables (such as API keys or tokens) are not passed to verification subprocesses by default.
- **Log redaction and truncation:** Captured verification output and failure details written to JSONL logs are scrubbed for values of parent environment variables whose names match `KEY|TOKEN|SECRET|PASSWORD` (case-insensitive, length >= 4), replacing them with `[redacted]`, and capped at 2,000 characters.
- **Inspect untrusted plans:** Verification commands still execute arbitrary shell commands as the current user. Inspect `project-files/end-state.md` and any variables added to `verification_env` before running untrusted plans.
- **Output containment:** Model-generated file writes are restricted to relative paths inside `project-files/project-output/` (absolute paths and `..` traversal are rejected), and symlinked `project-files` or `project-output` roots are refused.
- **Transport checks:** Model backends refuse to send an API key over plain `http://` to any non-localhost host (only `https://` or `localhost` / `127.0.0.1` / `::1` are permitted when an API key is configured). `prices --refresh` requires an `https://` URL (including after redirects) and enforces a 10 MiB response size cap.

## Secret Hygiene

- `config.yaml`, `.env`, and `.env.*` are listed in `.gitignore` and must never be committed.
- Local `pre-commit` hooks and GitHub Actions CI run `gitleaks` over the repository history to catch leaked credentials.

## Reporting a Vulnerability

Do not open a public GitHub issue for security vulnerabilities. Report vulnerabilities privately via GitHub Security Advisories on this repository (`https://github.com/LukeFX-445/token-offload/security/advisories/new`). Include a clear description of the issue, reproduction steps, and potential impact.

## Security Backlog

Tracked hardening items planned for future releases:

- **Code scanning (Finding 8):** Add a SHA-pinned CodeQL workflow for Python with `security-events: write` scoped to that job.
- **Target-file allowlist and `PYTHONPATH` scoping (Finding 11):** Restrict or flag model file writes outside declared `step.target_files`, and evaluate `PYTHONSAFEPATH` or tighter `PYTHONPATH` scoping during verification.
- **Wider backend error redaction (Finding 12):** Extend backend error redaction beyond the active backend's API key to cover other secret-looking environment variables and strip URL userinfo.
- **Rust YAML dependency migration (Finding 14):** Migrate `rust/` off `serde_yaml` (which pulls in unmaintained `unsafe-libyaml`, `RUSTSEC-2024-0449`) to a maintained YAML crate.

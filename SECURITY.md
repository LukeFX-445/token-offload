# Security Policy

## Project Status

`token-offload` is an early-stage project (v0.1.0). Security fixes are applied on the `main` branch.

## Execution Model and Environment Exposure

- **Verification commands run with `shell=True`:** Every verification command in `project-files/end-state.md` is executed via `subprocess.run(..., shell=True, cwd=output_root, env=...)` and inherits the full parent process environment (with `project-files/project-output/` prepended to `PYTHONPATH`).
- **Limit exported credentials:** Any environment variable exported in your shell (including API keys such as `OPENAI_API_KEY`, `HF_TOKEN`, or unrelated personal secrets) is visible to verification commands and to any generated code they run. Unset unneeded credentials before running `token-offload`, and inspect generated files and verification commands before running untrusted plans.
- **Output containment:** Model-generated file writes are restricted to relative paths inside `project-files/project-output/` (absolute paths and `..` traversal are rejected), but verification commands themselves execute arbitrary shell commands as the current user.

## Secret Hygiene

- `config.yaml`, `.env`, and `.env.*` are listed in `.gitignore` and must never be committed.
- Local `pre-commit` hooks and GitHub Actions CI run `gitleaks` over the repository history to catch leaked credentials.

## Reporting a Vulnerability

Do not open a public GitHub issue for security vulnerabilities. Report vulnerabilities privately via GitHub Security Advisories on this repository (`https://github.com/LukeFX-445/token-offload/security/advisories/new`). Include a clear description of the issue, reproduction steps, and potential impact.

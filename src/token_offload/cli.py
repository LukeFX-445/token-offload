"""Command-line interface for token-offload."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from token_offload.config import ConfigError, load_runtime_config, parse_tier_model_overrides
from token_offload.cost import CostError, calculate_costs, format_cost_report, load_prices, read_log
from token_offload.executor import ExecutorError, execute_run
from token_offload.parser import PlanParseError


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="token-offload",
        description="Run a project build plan against tiered models and report cost.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    run_parser = sub.add_parser("run", help="Execute or dry-run a project build plan")
    run_parser.add_argument("project_dir", help="Project directory containing project-files/")
    run_parser.add_argument("--config", dest="config_path", help="Path to config.yaml")
    run_parser.add_argument("--backend", choices=("hf", "openai"), help="Backend name")
    run_parser.add_argument("--base-url", dest="base_url", help="Backend base URL")
    run_parser.add_argument(
        "--tier-model",
        action="append",
        default=[],
        metavar="tier=model",
        help="Override a tier model, for example daily=ollama/qwen2.5-coder:7b",
    )
    run_parser.add_argument("--log", dest="log_path", help="JSONL log path")
    run_parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print the ordered plan without network calls or file writes",
    )

    cost_parser = sub.add_parser("cost", help="Print a cost report from a JSONL run log")
    cost_parser.add_argument("log_path", help="Path to a JSONL log")
    cost_parser.add_argument("--prices", dest="prices_path", help="Path to prices.yaml")
    return parser


def _default_prices_path() -> Path:
    cwd = Path.cwd() / "prices.yaml"
    if cwd.is_file():
        return cwd
    return Path(__file__).resolve().parent.parent.parent / "prices.yaml"


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "run":
            overrides = parse_tier_model_overrides(args.tier_model)
            config = load_runtime_config(
                config_path=args.config_path,
                backend=args.backend,
                base_url=args.base_url,
                tier_overrides=overrides,
                allow_missing_config=args.config_path is None,
            )
            result = execute_run(
                args.project_dir,
                config,
                dry_run=args.dry_run,
                log_path=args.log_path,
            )
            if result.dry_run:
                return 0
            if any(step.status == "fail" for step in result.steps.values()):
                return 1
            return 0
        if args.command == "cost":
            prices_path = Path(args.prices_path) if args.prices_path else _default_prices_path()
            records = read_log(Path(args.log_path))
            prices = load_prices(prices_path)
            summary = calculate_costs(records, prices)
            print(format_cost_report(summary))
            return 0
        parser.error(f"Unknown command {args.command}")
        return 2
    except (ConfigError, PlanParseError, CostError, ExecutorError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

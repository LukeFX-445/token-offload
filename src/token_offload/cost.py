"""JSONL run logs, price lookup, and cost reporting."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

REQUIRED_LOG_FIELDS = (
    "step_id",
    "tier",
    "model",
    "prompt_tokens",
    "completion_tokens",
    "latency_ms",
    "status",
    "attempt",
    "timestamp",
)

VALID_COST_TIERS = frozenset({"heavy", "daily", "prose"})


class CostError(ValueError):
    """Raised when logs or price files cannot be read."""


@dataclass
class PriceTable:
    currency: str
    unit: str
    note: str
    models: dict[str, dict[str, Any]]
    aliases: dict[str, str]
    local_prefixes: list[str]


@dataclass
class CostRow:
    step_id: str
    model: str
    prompt_tokens: int
    completion_tokens: int
    cost_usd: float | None
    label: str
    local: bool = False
    unknown: bool = False
    priced_as: str | None = None


@dataclass
class CostSummary:
    rows: list[CostRow] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    total_usd: float = 0.0
    currency: str = "USD"


def append_log_record(path: Path, record: dict[str, Any]) -> None:
    missing = [field for field in REQUIRED_LOG_FIELDS if field not in record]
    if missing:
        raise CostError(f"Log record missing fields: {', '.join(missing)}")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=True) + "\n")


def read_log(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        raise CostError(f"Log file not found: {path}")
    rows: list[dict[str, Any]] = []
    with path.open(encoding="utf-8") as handle:
        for line_no, line in enumerate(handle, start=1):
            stripped = line.strip()
            if not stripped:
                continue
            try:
                record = json.loads(stripped)
            except json.JSONDecodeError as exc:
                raise CostError(f"Invalid JSONL at {path}:{line_no}") from exc
            if not isinstance(record, dict):
                raise CostError(f"Log record at {path}:{line_no} is not an object")
            missing = [field for field in REQUIRED_LOG_FIELDS if field not in record]
            if missing:
                raise CostError(
                    f"Log record at {path}:{line_no} missing fields: {', '.join(missing)}"
                )
            rows.append(record)
    return rows


def load_prices(path: Path) -> PriceTable:
    if not path.is_file():
        raise CostError(f"Prices file not found: {path}")
    with path.open(encoding="utf-8") as handle:
        data = yaml.safe_load(handle) or {}
    if not isinstance(data, dict):
        raise CostError(f"Prices file {path} must contain a mapping")
    models = data.get("models") or {}
    aliases = data.get("aliases") or {}
    prefixes = data.get("local_prefixes") or []
    if not isinstance(models, dict) or not isinstance(aliases, dict):
        raise CostError("Prices file models and aliases must be mappings")
    return PriceTable(
        currency=str(data.get("currency") or "USD"),
        unit=str(data.get("unit") or "per_1m_tokens"),
        note=str(data.get("note") or ""),
        models=models,
        aliases={str(key): str(value) for key, value in aliases.items()},
        local_prefixes=[str(item) for item in prefixes],
    )


def resolve_model_name(model: str, prices: PriceTable) -> str | None:
    if model in prices.models:
        return model
    if model in prices.aliases:
        return prices.aliases[model]
    return None


def is_local_model(model: str, prices: PriceTable) -> bool:
    return any(model.startswith(prefix) for prefix in prices.local_prefixes)


def price_tokens(
    model: str,
    prompt_tokens: int,
    completion_tokens: int,
    prices: PriceTable,
) -> tuple[float | None, str, bool, bool]:
    if is_local_model(model, prices):
        return 0.0, "local/self-hosted estimate", True, False
    canonical = resolve_model_name(model, prices)
    if canonical is None:
        return None, f"unknown model {model}", False, True
    entry = prices.models[canonical]
    input_rate = float(entry["input_per_million"])
    output_rate = float(entry["output_per_million"])
    cost = (prompt_tokens / 1_000_000) * input_rate + (completion_tokens / 1_000_000) * output_rate
    return cost, canonical, False, False


def parse_price_as(values: list[str] | None) -> dict[str, str]:
    """Parse repeated tier=model values from --price-as."""
    overrides: dict[str, str] = {}
    for item in values or []:
        if "=" not in item:
            raise CostError(f"Invalid --price-as value {item!r}; expected tier=model")
        tier, model = item.split("=", 1)
        tier = tier.strip().lower()
        model = model.strip()
        if not tier or not model:
            raise CostError(f"Invalid --price-as value {item!r}; expected tier=model")
        if tier not in VALID_COST_TIERS:
            raise CostError(
                f"Invalid tier {tier!r} in --price-as; expected heavy, daily, or prose"
            )
        overrides[tier] = model
    return overrides


def _priced_as_label(model: str, prices: PriceTable, local: bool, unknown: bool) -> str:
    if unknown:
        return model
    if local:
        return model
    canonical = resolve_model_name(model, prices)
    return canonical or model


def calculate_costs(
    records: list[dict[str, Any]],
    prices: PriceTable,
    price_as: dict[str, str] | None = None,
) -> CostSummary:
    summary = CostSummary(currency=prices.currency)
    warned: set[str] = set()
    overrides = price_as or {}
    for record in records:
        model = str(record["model"])
        prompt_tokens = int(record["prompt_tokens"])
        completion_tokens = int(record["completion_tokens"])
        tier = str(record["tier"]).strip().lower()
        override = overrides.get(tier)
        pricing_model = override if override else model
        cost, label, local, unknown = price_tokens(
            pricing_model, prompt_tokens, completion_tokens, prices
        )
        priced_as = (
            _priced_as_label(pricing_model, prices, local, unknown) if override else None
        )
        warn_name = pricing_model if override else model
        if unknown and warn_name not in warned:
            summary.warnings.append(
                f"Unknown model {warn_name!r}: no published price is available, "
                "so this usage is excluded from the total."
            )
            warned.add(warn_name)
        if cost is not None:
            summary.total_usd += cost
        summary.rows.append(
            CostRow(
                step_id=str(record["step_id"]),
                model=model,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                cost_usd=cost,
                label=label,
                local=local,
                unknown=unknown,
                priced_as=priced_as,
            )
        )
    return summary


def format_cost_report(summary: CostSummary) -> str:
    lines = [
        f"Cost report ({summary.currency} per 1,000,000 tokens)",
        f"{'step':<8} {'model':<42} {'prompt':>10} {'completion':>12} {'cost':>12}  note",
    ]
    for row in summary.rows:
        if row.cost_usd is None:
            cost_text = "unknown"
        else:
            cost_text = f"{row.cost_usd:.4f}"
        if row.priced_as is not None:
            if row.unknown:
                note = f"priced as unknown model {row.priced_as}"
            else:
                note = f"priced as {row.priced_as}"
        else:
            note = row.label
        lines.append(
            f"{row.step_id:<8} {row.model:<42} {row.prompt_tokens:>10} "
            f"{row.completion_tokens:>12} {cost_text:>12}  {note}"
        )
    lines.append(f"Total known cost: {summary.total_usd:.4f} {summary.currency}")
    for warning in summary.warnings:
        lines.append(f"Warning: {warning}")
    return "\n".join(lines)

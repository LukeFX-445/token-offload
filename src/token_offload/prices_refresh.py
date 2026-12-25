"""Fetch OpenRouter prices and update prices.yaml for configured models."""

from __future__ import annotations

import json
import os
import re
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from token_offload.config import RuntimeConfig
from token_offload.cost import CostError, load_prices

OPENROUTER_MODELS_URL = "https://openrouter.ai/api/v1/models"
REFRESH_TIMEOUT_SECONDS = 30
MAX_RESPONSE_BYTES = 10 * 1024 * 1024
_TOP_LEVEL_KEY = re.compile(r"^[A-Za-z0-9_][^:]*:")
_MODEL_KEY = re.compile(r"^  ([^:#\n]+):\s*(?:#.*)?$")
_FIELD_LINE = re.compile(
    r"^    (input_per_million|output_per_million|source_url|checked_date):\s*.*$"
)


class PriceRefreshError(ValueError):
    """Raised when prices cannot be refreshed."""


@dataclass
class ModelPriceUpdate:
    key: str
    configured_model: str
    input_per_million: Decimal
    output_per_million: Decimal
    old_input: Any
    old_output: Any
    is_new: bool


def _normalise_name(value: str) -> str:
    return value.strip().lower()


def _last_path_segment(value: str) -> str:
    cleaned = value.strip()
    if "/" in cleaned:
        return cleaned.rsplit("/", 1)[-1]
    return cleaned


def _name_variants(value: str) -> set[str]:
    cleaned = value.strip()
    if not cleaned:
        return set()
    variants = {_normalise_name(cleaned), _normalise_name(_last_path_segment(cleaned))}
    return {item for item in variants if item}


def _alias_related_names(model: str, aliases: dict[str, str]) -> set[str]:
    names = {model}
    needle = _normalise_name(model)
    for alias, canonical in aliases.items():
        alias_names = _name_variants(alias)
        canonical_names = _name_variants(canonical)
        if needle in alias_names or needle in canonical_names:
            names.add(alias)
            names.add(canonical)
        if _normalise_name(alias) == needle or _normalise_name(canonical) == needle:
            names.add(alias)
            names.add(canonical)
    related: set[str] = set()
    for name in names:
        related.update(_name_variants(name))
        related.add(name)
    return related


def _parse_per_token(raw: Any) -> Decimal | None:
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    try:
        value = Decimal(text)
    except (InvalidOperation, ValueError):
        return None
    if value < 0:
        return None
    return value


def per_token_to_per_million(raw: Any) -> Decimal | None:
    value = _parse_per_token(raw)
    if value is None:
        return None
    return (value * Decimal("1000000")).normalize()


def format_yaml_number(value: Decimal) -> str:
    text = format(value, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def _entry_price_pair(entry: dict[str, Any]) -> tuple[Decimal, Decimal] | None:
    pricing = entry.get("pricing")
    if not isinstance(pricing, dict):
        return None
    prompt = per_token_to_per_million(pricing.get("prompt"))
    completion = per_token_to_per_million(pricing.get("completion"))
    if prompt is None or completion is None:
        return None
    return prompt, completion


def _entry_variants(entry: dict[str, Any]) -> set[str]:
    variants: set[str] = set()
    for key in ("id", "name"):
        raw = entry.get(key)
        if raw is None:
            continue
        variants.update(_name_variants(str(raw)))
    return variants


def match_openrouter_entry(
    model: str,
    entries: list[dict[str, Any]],
    aliases: dict[str, str],
) -> dict[str, Any] | None:
    candidates = {_normalise_name(name) for name in _alias_related_names(model, aliases)}
    candidates.update(_name_variants(model))
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        if candidates & _entry_variants(entry):
            if _entry_price_pair(entry) is not None:
                return entry
    return None


def resolve_prices_key(model: str, models: dict[str, Any], aliases: dict[str, str]) -> str | None:
    if model in models:
        return model
    for key in models:
        if _normalise_name(str(key)) == _normalise_name(model):
            return str(key)
    canonical = aliases.get(model)
    if canonical and canonical in models:
        return canonical
    for alias, target in aliases.items():
        if _normalise_name(alias) == _normalise_name(model) and target in models:
            return target
        if _normalise_name(target) == _normalise_name(model) and target in models:
            return target
        if _normalise_name(target) == _normalise_name(model):
            for key in models:
                if _normalise_name(str(key)) == _normalise_name(target):
                    return str(key)
    return None


def fetch_openrouter_models(url: str = OPENROUTER_MODELS_URL) -> list[dict[str, Any]]:
    if urllib.parse.urlparse(url).scheme.lower() != "https":
        raise PriceRefreshError(f"OpenRouter URL must use https: {url}")
    request = urllib.request.Request(url, method="GET")
    try:
        with urllib.request.urlopen(request, timeout=REFRESH_TIMEOUT_SECONDS) as response:
            final_url = response.geturl()
            if urllib.parse.urlparse(final_url).scheme.lower() != "https":
                raise PriceRefreshError(
                    f"OpenRouter request redirected to non-https URL: {final_url}"
                )
            raw = response.read(MAX_RESPONSE_BYTES + 1)
    except urllib.error.HTTPError as exc:
        raise PriceRefreshError(
            f"OpenRouter request failed with HTTP {exc.code}: {exc.reason}"
        ) from exc
    except urllib.error.URLError as exc:
        raise PriceRefreshError(f"OpenRouter request failed: {exc.reason}") from exc
    except TimeoutError as exc:
        raise PriceRefreshError("OpenRouter request timed out") from exc
    if len(raw) > MAX_RESPONSE_BYTES:
        raise PriceRefreshError(
            f"OpenRouter response exceeded maximum size of {MAX_RESPONSE_BYTES} bytes"
        )
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise PriceRefreshError("OpenRouter returned invalid JSON") from exc
    if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
        raise PriceRefreshError("OpenRouter returned an unexpected JSON shape")
    entries: list[dict[str, Any]] = []
    for item in payload["data"]:
        if isinstance(item, dict):
            entries.append(item)
    if payload["data"] and not entries:
        raise PriceRefreshError("OpenRouter returned an unexpected JSON shape")
    return entries


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _split_keepends(text: str) -> list[str]:
    if text == "":
        return []
    return text.splitlines(keepends=True)


def _line_body(line: str) -> str:
    return line.rstrip("\r\n")


def _newline_of(line: str) -> str:
    if line.endswith("\r\n"):
        return "\r\n"
    if line.endswith("\n"):
        return "\n"
    return "\n"


def _models_section_bounds(lines: list[str]) -> tuple[int, int]:
    start = None
    for index, line in enumerate(lines):
        if _line_body(line).startswith("models:"):
            start = index
            break
    if start is None:
        raise PriceRefreshError("Prices file is missing a models mapping")
    end = len(lines)
    for index in range(start + 1, len(lines)):
        body = _line_body(lines[index])
        if body and not body.startswith(" ") and _TOP_LEVEL_KEY.match(body):
            end = index
            break
    return start, end


def _model_blocks(lines: list[str], start: int, end: int) -> list[tuple[str, int, int]]:
    blocks: list[tuple[str, int, int]] = []
    index = start + 1
    while index < end:
        body = _line_body(lines[index])
        match = _MODEL_KEY.match(body)
        if match:
            key = match.group(1).strip().strip("'\"")
            block_start = index
            index += 1
            while index < end:
                next_body = _line_body(lines[index])
                if _MODEL_KEY.match(next_body):
                    break
                if next_body and not next_body.startswith(" "):
                    break
                index += 1
            blocks.append((key, block_start, index))
            continue
        index += 1
    return blocks


def _update_model_block(
    lines: list[str],
    start: int,
    end: int,
    update: ModelPriceUpdate,
    checked: str,
) -> list[str]:
    newline = _newline_of(lines[start]) if lines else "\n"
    replacements = {
        "input_per_million": format_yaml_number(update.input_per_million),
        "output_per_million": format_yaml_number(update.output_per_million),
        "source_url": f'"{OPENROUTER_MODELS_URL}"',
        "checked_date": f'"{checked}"',
    }
    seen: set[str] = set()
    updated: list[str] = [lines[start]]
    insert_at = 1
    for line in lines[start + 1 : end]:
        body = _line_body(line)
        match = _FIELD_LINE.match(body)
        if match:
            field = match.group(1)
            seen.add(field)
            updated.append(f"    {field}: {replacements[field]}{newline}")
        else:
            updated.append(line)
        if body.strip():
            insert_at = len(updated)
    missing = [field for field in replacements if field not in seen]
    extra = [f"    {field}: {replacements[field]}{newline}" for field in missing]
    if extra:
        updated[insert_at:insert_at] = extra
    return updated


def _new_model_block(update: ModelPriceUpdate, checked: str, newline: str) -> list[str]:
    return [
        f"  {update.key}:{newline}",
        f"    input_per_million: {format_yaml_number(update.input_per_million)}{newline}",
        f"    output_per_million: {format_yaml_number(update.output_per_million)}{newline}",
        f'    source_url: "{OPENROUTER_MODELS_URL}"{newline}',
        f'    checked_date: "{checked}"{newline}',
    ]


def apply_price_updates(text: str, updates: list[ModelPriceUpdate], checked: str) -> str:
    lines = _split_keepends(text)
    if not lines:
        raise PriceRefreshError("Prices file is empty")
    newline = _newline_of(lines[0])
    start, end = _models_section_bounds(lines)
    by_key = {update.key: update for update in updates if not update.is_new}
    new_updates = [update for update in updates if update.is_new]

    rebuilt: list[str] = lines[: start + 1]
    index = start + 1
    blocks = _model_blocks(lines, start, end)
    block_starts = {block_start: (key, block_end) for key, block_start, block_end in blocks}

    while index < end:
        if index in block_starts:
            key, block_end = block_starts[index]
            if key in by_key:
                rebuilt.extend(_update_model_block(lines, index, block_end, by_key[key], checked))
            else:
                rebuilt.extend(lines[index:block_end])
            index = block_end
            continue
        rebuilt.append(lines[index])
        index += 1

    if new_updates:
        insertion = _models_section_bounds(rebuilt)[1]
        extra: list[str] = []
        if rebuilt and not rebuilt[insertion - 1].endswith(("\n", "\r\n")):
            rebuilt[insertion - 1] = rebuilt[insertion - 1] + newline
        for update in new_updates:
            extra.extend(_new_model_block(update, checked, newline))
        rebuilt[insertion:insertion] = extra

    rebuilt.extend(lines[end:])
    return "".join(rebuilt)


def refresh_prices(config: RuntimeConfig, prices_path: Path) -> list[str]:
    if not prices_path.is_file():
        raise PriceRefreshError(f"Prices file not found: {prices_path}")
    try:
        table = load_prices(prices_path)
    except CostError as exc:
        raise PriceRefreshError(str(exc)) from exc

    original = prices_path.read_text(encoding="utf-8")
    entries = fetch_openrouter_models()
    checked = date.today().isoformat()
    configured = config.configured_models()
    unmatched: list[str] = []
    updates: list[ModelPriceUpdate] = []

    for model in configured:
        entry = match_openrouter_entry(model, entries, table.aliases)
        if entry is None:
            unmatched.append(model)
            continue
        prices = _entry_price_pair(entry)
        if prices is None:
            unmatched.append(model)
            continue
        input_price, output_price = prices
        existing_key = resolve_prices_key(model, table.models, table.aliases)
        key = existing_key or model
        old_entry = table.models.get(key) if existing_key else None
        updates.append(
            ModelPriceUpdate(
                key=key,
                configured_model=model,
                input_per_million=input_price,
                output_per_million=output_price,
                old_input=None if old_entry is None else old_entry.get("input_per_million"),
                old_output=None if old_entry is None else old_entry.get("output_per_million"),
                is_new=existing_key is None,
            )
        )

    messages: list[str] = []
    if updates:
        try:
            updated_text = apply_price_updates(original, updates, checked)
        except PriceRefreshError:
            raise
        except Exception as exc:
            raise PriceRefreshError(f"Could not update prices file: {exc}") from exc
        _atomic_write(prices_path, updated_text)
        for update in updates:
            old_in = "none" if update.old_input is None else update.old_input
            old_out = "none" if update.old_output is None else update.old_output
            messages.append(
                "Updated "
                f"{update.configured_model}: input {old_in} -> "
                f"{format_yaml_number(update.input_per_million)}, output {old_out} -> "
                f"{format_yaml_number(update.output_per_million)}"
            )
    else:
        messages.append("No configured model prices were updated.")

    for model in unmatched:
        messages.append(f"Warning: unmatched configured model {model!r}")
    return messages

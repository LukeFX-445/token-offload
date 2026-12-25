//! JSONL run log reader, `prices.yaml` lookup, and cost reporting.

use std::collections::{HashMap, HashSet};
use std::fs;
use std::path::Path;

use serde::{Deserialize, Serialize};
use thiserror::Error;

/// Required fields in every JSONL log record.
pub const REQUIRED_LOG_FIELDS: [&str; 9] = [
    "step_id",
    "tier",
    "model",
    "prompt_tokens",
    "completion_tokens",
    "latency_ms",
    "status",
    "attempt",
    "timestamp",
];

/// Valid tiers for `--price-as`.
pub const VALID_COST_TIERS: [&str; 3] = ["heavy", "daily", "prose"];

/// Error returned when logs, price tables, or `--price-as` flags are invalid.
#[derive(Debug, Error, Clone, PartialEq, Eq)]
#[error("{message}")]
pub struct CostError {
    pub message: String,
}

impl CostError {
    fn new(message: impl Into<String>) -> Self {
        Self {
            message: message.into(),
        }
    }
}

/// Pricing rates for a single canonical cloud model.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct ModelPrice {
    pub input_per_million: f64,
    pub output_per_million: f64,
}

/// Parsed `prices.yaml` table.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct PriceTable {
    pub currency: String,
    pub unit: String,
    pub note: String,
    pub models: HashMap<String, ModelPrice>,
    pub aliases: HashMap<String, String>,
    pub local_prefixes: Vec<String>,
}

/// A validated JSONL log record.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct LogRecord {
    pub step_id: String,
    pub tier: String,
    pub model: String,
    pub prompt_tokens: u64,
    pub completion_tokens: u64,
    pub latency_ms: i64,
    pub status: String,
    pub attempt: i64,
    pub timestamp: String,
}

/// One line in a cost report.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct CostRow {
    pub step_id: String,
    pub model: String,
    pub prompt_tokens: u64,
    pub completion_tokens: u64,
    pub cost_usd: Option<f64>,
    pub label: String,
    pub local: bool,
    pub unknown: bool,
    pub priced_as: Option<String>,
}

/// Full cost summary over a JSONL run log.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct CostSummary {
    pub rows: Vec<CostRow>,
    pub warnings: Vec<String>,
    pub total_usd: f64,
    pub currency: String,
}

fn json_value_to_string(value: &serde_json::Value) -> String {
    match value {
        serde_json::Value::String(s) => s.clone(),
        other => other.to_string(),
    }
}

fn json_value_to_u64(
    value: &serde_json::Value,
    field: &str,
    path: &Path,
    line_no: usize,
) -> Result<u64, CostError> {
    if let Some(v) = value.as_u64() {
        return Ok(v);
    }
    if let Some(s) = value.as_str() {
        if let Ok(v) = s.trim().parse::<u64>() {
            return Ok(v);
        }
    }
    Err(CostError::new(format!(
        "Log record at {}:{line_no} has invalid integer field {field}",
        path.display()
    )))
}

fn json_value_to_i64(
    value: &serde_json::Value,
    field: &str,
    path: &Path,
    line_no: usize,
) -> Result<i64, CostError> {
    if let Some(v) = value.as_i64() {
        return Ok(v);
    }
    if let Some(s) = value.as_str() {
        if let Ok(v) = s.trim().parse::<i64>() {
            return Ok(v);
        }
    }
    Err(CostError::new(format!(
        "Log record at {}:{line_no} has invalid integer field {field}",
        path.display()
    )))
}

/// Read and validate all non-empty JSONL records from `path`.
pub fn read_log(path: &Path) -> Result<Vec<LogRecord>, CostError> {
    if !path.is_file() {
        return Err(CostError::new(format!(
            "Log file not found: {}",
            path.display()
        )));
    }
    let content = fs::read_to_string(path).map_err(|err| {
        CostError::new(format!("Failed to read log file {}: {err}", path.display()))
    })?;
    let mut rows = Vec::new();
    for (idx, line) in content.lines().enumerate() {
        let line_no = idx + 1;
        let stripped = line.trim();
        if stripped.is_empty() {
            continue;
        }
        let parsed: serde_json::Value = serde_json::from_str(stripped).map_err(|_| {
            CostError::new(format!("Invalid JSONL at {}:{line_no}", path.display()))
        })?;
        let Some(map) = parsed.as_object() else {
            return Err(CostError::new(format!(
                "Log record at {}:{line_no} is not an object",
                path.display()
            )));
        };
        let missing: Vec<&str> = REQUIRED_LOG_FIELDS
            .iter()
            .copied()
            .filter(|field| !map.contains_key(*field))
            .collect();
        if !missing.is_empty() {
            return Err(CostError::new(format!(
                "Log record at {}:{line_no} missing fields: {}",
                path.display(),
                missing.join(", ")
            )));
        }
        rows.push(LogRecord {
            step_id: json_value_to_string(&map["step_id"]),
            tier: json_value_to_string(&map["tier"]),
            model: json_value_to_string(&map["model"]),
            prompt_tokens: json_value_to_u64(
                &map["prompt_tokens"],
                "prompt_tokens",
                path,
                line_no,
            )?,
            completion_tokens: json_value_to_u64(
                &map["completion_tokens"],
                "completion_tokens",
                path,
                line_no,
            )?,
            latency_ms: json_value_to_i64(&map["latency_ms"], "latency_ms", path, line_no)?,
            status: json_value_to_string(&map["status"]),
            attempt: json_value_to_i64(&map["attempt"], "attempt", path, line_no)?,
            timestamp: json_value_to_string(&map["timestamp"]),
        });
    }
    Ok(rows)
}

fn yaml_scalar_to_string(value: &serde_yaml::Value) -> String {
    match value {
        serde_yaml::Value::String(s) => s.clone(),
        serde_yaml::Value::Number(n) => n.to_string(),
        serde_yaml::Value::Bool(b) => b.to_string(),
        serde_yaml::Value::Null => String::new(),
        other => format!("{other:?}"),
    }
}

fn yaml_to_f64(value: &serde_yaml::Value, model: &str, field: &str) -> Result<f64, CostError> {
    if let Some(v) = value.as_f64() {
        return Ok(v);
    }
    if let Some(v) = value.as_i64() {
        return Ok(v as f64);
    }
    if let Some(v) = value.as_u64() {
        return Ok(v as f64);
    }
    if let Some(s) = value.as_str() {
        if let Ok(v) = s.trim().parse::<f64>() {
            return Ok(v);
        }
    }
    Err(CostError::new(format!(
        "Prices file model '{model}' has invalid numeric field {field}"
    )))
}

/// Load a `prices.yaml` file.
pub fn load_prices(path: &Path) -> Result<PriceTable, CostError> {
    if !path.is_file() {
        return Err(CostError::new(format!(
            "Prices file not found: {}",
            path.display()
        )));
    }
    let text = fs::read_to_string(path).map_err(|err| {
        CostError::new(format!(
            "Failed to read prices file {}: {err}",
            path.display()
        ))
    })?;
    let raw: serde_yaml::Value = serde_yaml::from_str(&text).map_err(|err| {
        CostError::new(format!(
            "Invalid YAML in prices file {}: {err}",
            path.display()
        ))
    })?;
    let mapping = match &raw {
        serde_yaml::Value::Null => serde_yaml::Mapping::new(),
        serde_yaml::Value::Mapping(m) => m.clone(),
        _ => {
            return Err(CostError::new(format!(
                "Prices file {} must contain a mapping",
                path.display()
            )));
        }
    };

    let currency = mapping
        .get("currency")
        .filter(|v| !v.is_null())
        .map(yaml_scalar_to_string)
        .filter(|s| !s.is_empty())
        .unwrap_or_else(|| "USD".to_string());
    let unit = mapping
        .get("unit")
        .filter(|v| !v.is_null())
        .map(yaml_scalar_to_string)
        .filter(|s| !s.is_empty())
        .unwrap_or_else(|| "per_1m_tokens".to_string());
    let note = mapping
        .get("note")
        .filter(|v| !v.is_null())
        .map(yaml_scalar_to_string)
        .unwrap_or_default();

    let mut models = HashMap::new();
    if let Some(models_val) = mapping.get("models").filter(|v| !v.is_null()) {
        let Some(models_map) = models_val.as_mapping() else {
            return Err(CostError::new(
                "Prices file models and aliases must be mappings",
            ));
        };
        for (k, v) in models_map {
            let model_name = yaml_scalar_to_string(k);
            let Some(entry_map) = v.as_mapping() else {
                return Err(CostError::new(format!(
                    "Prices file model '{model_name}' must be a mapping"
                )));
            };
            let input_val = entry_map.get("input_per_million").ok_or_else(|| {
                CostError::new(format!(
                    "Prices file model '{model_name}' missing input_per_million"
                ))
            })?;
            let output_val = entry_map.get("output_per_million").ok_or_else(|| {
                CostError::new(format!(
                    "Prices file model '{model_name}' missing output_per_million"
                ))
            })?;
            let input_per_million = yaml_to_f64(input_val, &model_name, "input_per_million")?;
            let output_per_million = yaml_to_f64(output_val, &model_name, "output_per_million")?;
            models.insert(
                model_name,
                ModelPrice {
                    input_per_million,
                    output_per_million,
                },
            );
        }
    }

    let mut aliases = HashMap::new();
    if let Some(aliases_val) = mapping.get("aliases").filter(|v| !v.is_null()) {
        let Some(aliases_map) = aliases_val.as_mapping() else {
            return Err(CostError::new(
                "Prices file models and aliases must be mappings",
            ));
        };
        for (k, v) in aliases_map {
            aliases.insert(yaml_scalar_to_string(k), yaml_scalar_to_string(v));
        }
    }

    let mut local_prefixes = Vec::new();
    if let Some(prefixes_val) = mapping.get("local_prefixes").filter(|v| !v.is_null()) {
        let Some(seq) = prefixes_val.as_sequence() else {
            return Err(CostError::new(
                "Prices file local_prefixes must be a sequence",
            ));
        };
        for item in seq {
            local_prefixes.push(yaml_scalar_to_string(item));
        }
    }

    Ok(PriceTable {
        currency,
        unit,
        note,
        models,
        aliases,
        local_prefixes,
    })
}

/// Resolve a model name or alias to its canonical key in `prices.models`.
pub fn resolve_model_name<'a>(model: &'a str, prices: &'a PriceTable) -> Option<&'a str> {
    if let Some((key, _)) = prices.models.get_key_value(model) {
        return Some(key.as_str());
    }
    if let Some(canonical) = prices.aliases.get(model) {
        return Some(canonical.as_str());
    }
    None
}

/// Return `true` if `model` begins with any configured local prefix.
pub fn is_local_model(model: &str, prices: &PriceTable) -> bool {
    prices
        .local_prefixes
        .iter()
        .any(|prefix| model.starts_with(prefix.as_str()))
}

/// Calculate token cost for a single record.
///
/// Returns `(cost_usd, label, local, unknown)`.
pub fn price_tokens(
    model: &str,
    prompt_tokens: u64,
    completion_tokens: u64,
    prices: &PriceTable,
) -> (Option<f64>, String, bool, bool) {
    if is_local_model(model, prices) {
        return (
            Some(0.0),
            "local/self-hosted estimate".to_string(),
            true,
            false,
        );
    }
    let Some(canonical) = resolve_model_name(model, prices) else {
        return (None, format!("unknown model {model}"), false, true);
    };
    let Some(entry) = prices.models.get(canonical) else {
        return (None, format!("unknown model {model}"), false, true);
    };
    let cost = (prompt_tokens as f64 / 1_000_000.0) * entry.input_per_million
        + (completion_tokens as f64 / 1_000_000.0) * entry.output_per_million;
    (Some(cost), canonical.to_string(), false, false)
}

/// Parse repeated `tier=model` values from `--price-as`.
pub fn parse_price_as<S: AsRef<str>>(values: &[S]) -> Result<HashMap<String, String>, CostError> {
    let mut overrides = HashMap::new();
    for raw in values {
        let item = raw.as_ref();
        let Some((raw_tier, raw_model)) = item.split_once('=') else {
            return Err(CostError::new(format!(
                "Invalid --price-as value '{item}'; expected tier=model"
            )));
        };
        let tier = raw_tier.trim().to_lowercase();
        let model = raw_model.trim();
        if tier.is_empty() || model.is_empty() {
            return Err(CostError::new(format!(
                "Invalid --price-as value '{item}'; expected tier=model"
            )));
        }
        if !VALID_COST_TIERS.contains(&tier.as_str()) {
            return Err(CostError::new(format!(
                "Invalid tier '{tier}' in --price-as; expected heavy, daily, or prose"
            )));
        }
        overrides.insert(tier, model.to_string());
    }
    Ok(overrides)
}

fn priced_as_label(model: &str, prices: &PriceTable, local: bool, unknown: bool) -> String {
    if unknown || local {
        return model.to_string();
    }
    resolve_model_name(model, prices)
        .unwrap_or(model)
        .to_string()
}

/// Calculate costs across all JSONL records using `prices` and optional `price_as` tier overrides.
pub fn calculate_costs(
    records: &[LogRecord],
    prices: &PriceTable,
    price_as: Option<&HashMap<String, String>>,
) -> CostSummary {
    let mut summary = CostSummary {
        rows: Vec::with_capacity(records.len()),
        warnings: Vec::new(),
        total_usd: 0.0,
        currency: prices.currency.clone(),
    };
    let mut warned: HashSet<String> = HashSet::new();
    let empty_overrides = HashMap::new();
    let overrides = price_as.unwrap_or(&empty_overrides);

    for record in records {
        let tier = record.tier.trim().to_lowercase();
        let override_model = overrides.get(&tier).map(String::as_str);
        let pricing_model = override_model.unwrap_or(record.model.as_str());
        let (cost, label, local, unknown) = price_tokens(
            pricing_model,
            record.prompt_tokens,
            record.completion_tokens,
            prices,
        );
        let priced_as =
            override_model.map(|_| priced_as_label(pricing_model, prices, local, unknown));
        let warn_name = if override_model.is_some() {
            pricing_model
        } else {
            record.model.as_str()
        };
        if unknown && warned.insert(warn_name.to_string()) {
            summary.warnings.push(format!(
                "Unknown model '{warn_name}': no published price is available, so this usage is excluded from the total."
            ));
        }
        if let Some(c) = cost {
            summary.total_usd += c;
        }
        summary.rows.push(CostRow {
            step_id: record.step_id.clone(),
            model: record.model.clone(),
            prompt_tokens: record.prompt_tokens,
            completion_tokens: record.completion_tokens,
            cost_usd: cost,
            label,
            local,
            unknown,
            priced_as,
        });
    }
    summary
}

/// Format a `CostSummary` as a human-readable report matching Python's `format_cost_report`.
pub fn format_cost_report(summary: &CostSummary) -> String {
    let mut lines = vec![
        format!("Cost report ({} per 1,000,000 tokens)", summary.currency),
        format!(
            "{:<8} {:<42} {:>10} {:>12} {:>12}  note",
            "step", "model", "prompt", "completion", "cost"
        ),
    ];
    for row in &summary.rows {
        let cost_text = match row.cost_usd {
            Some(c) => format!("{c:.4}"),
            None => "unknown".to_string(),
        };
        let note = match &row.priced_as {
            Some(pa) if row.unknown => format!("priced as unknown model {pa}"),
            Some(pa) => format!("priced as {pa}"),
            None => row.label.clone(),
        };
        lines.push(format!(
            "{:<8} {:<42} {:>10} {:>12} {:>12}  {}",
            row.step_id, row.model, row.prompt_tokens, row.completion_tokens, cost_text, note
        ));
    }
    lines.push(format!(
        "Total known cost: {:.4} {}",
        summary.total_usd, summary.currency
    ));
    for warning in &summary.warnings {
        lines.push(format!("Warning: {warning}"));
    }
    lines.join("\n")
}

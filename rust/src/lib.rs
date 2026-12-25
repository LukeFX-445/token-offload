//! Experimental Rust core for token-offload.
//!
//! Implements the `build-plan.md` parser, dependency validation and deterministic
//! topological sort, and JSONL cost calculation from `prices.yaml`, matching the
//! Python implementation in `src/token_offload/`.

pub mod cost;
pub mod parser;

pub use cost::{
    calculate_costs, format_cost_report, is_local_model, load_prices, parse_price_as, price_tokens,
    read_log, resolve_model_name, CostError, CostRow, CostSummary, LogRecord, ModelPrice,
    PriceTable, REQUIRED_LOG_FIELDS, VALID_COST_TIERS,
};
pub use parser::{
    is_safe_relative_path, load_build_plan, parse_build_plan, topological_sort, BuildPlan,
    PlanParseError, PlanStep, VALID_TIERS,
};

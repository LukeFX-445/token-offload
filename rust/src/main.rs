//! Small CLI for `token-offload-core`.
//!
//! Usage:
//!   token-offload-core parse <plan>
//!   token-offload-core cost <jsonl> [--prices <prices.yaml>] [--price-as <tier=model>...]

use std::env;
use std::path::{Path, PathBuf};
use std::process::ExitCode;

use token_offload_core::{
    calculate_costs, format_cost_report, load_build_plan, load_prices, parse_price_as, read_log,
};

fn usage() -> &'static str {
    "Usage:
  token-offload-core parse <plan>
  token-offload-core cost <jsonl> [--prices <prices.yaml>] [--price-as <tier=model>...]

Commands:
  parse <plan>    Parse build-plan.md (or a project dir containing project-files/build-plan.md)
                  and print the deterministic topological step order, one ID per line.
  cost <jsonl>    Read a JSONL run log, calculate costs from prices.yaml, and print the report."
}

fn resolve_plan_path(input: &str) -> PathBuf {
    let path = PathBuf::from(input);
    if path.is_dir() {
        let nested = path.join("project-files").join("build-plan.md");
        if nested.is_file() {
            return nested;
        }
    }
    path
}

fn resolve_default_prices_path() -> PathBuf {
    let local = Path::new("prices.yaml");
    if local.is_file() {
        return local.to_path_buf();
    }
    let parent = Path::new("../prices.yaml");
    if parent.is_file() {
        return parent.to_path_buf();
    }
    local.to_path_buf()
}

fn run_parse(args: &[String]) -> Result<(), String> {
    if args.len() != 1 || matches!(args[0].as_str(), "-h" | "--help") {
        return Err("Usage: token-offload-core parse <plan>".to_string());
    }
    let plan_path = resolve_plan_path(&args[0]);
    let plan = load_build_plan(&plan_path).map_err(|e| e.to_string())?;
    for step in &plan.ordered_steps {
        println!("{}", step.step_id);
    }
    Ok(())
}

fn run_cost(args: &[String]) -> Result<(), String> {
    if args.is_empty() || matches!(args[0].as_str(), "-h" | "--help") {
        return Err(
            "Usage: token-offload-core cost <jsonl> [--prices <prices.yaml>] [--price-as <tier=model>...]"
                .to_string(),
        );
    }
    let mut jsonl_path: Option<PathBuf> = None;
    let mut prices_path: Option<PathBuf> = None;
    let mut price_as_raw: Vec<String> = Vec::new();

    let mut i = 0;
    while i < args.len() {
        match args[i].as_str() {
            "--prices" => {
                i += 1;
                let Some(val) = args.get(i) else {
                    return Err("--prices requires a path argument".to_string());
                };
                prices_path = Some(PathBuf::from(val));
            }
            "--price-as" => {
                i += 1;
                let Some(val) = args.get(i) else {
                    return Err("--price-as requires a tier=model argument".to_string());
                };
                price_as_raw.push(val.clone());
            }
            flag if flag.starts_with("--prices=") => {
                prices_path = Some(PathBuf::from(&flag["--prices=".len()..]));
            }
            flag if flag.starts_with("--price-as=") => {
                price_as_raw.push(flag["--price-as=".len()..].to_string());
            }
            flag if flag.starts_with('-') => {
                return Err(format!("Unknown option: {flag}"));
            }
            positional => {
                if jsonl_path.is_some() {
                    return Err(format!("Unexpected extra argument: {positional}"));
                }
                jsonl_path = Some(PathBuf::from(positional));
            }
        }
        i += 1;
    }

    let Some(jsonl) = jsonl_path else {
        return Err("Missing required <jsonl> path".to_string());
    };
    let prices_file = prices_path.unwrap_or_else(resolve_default_prices_path);
    let overrides = parse_price_as(&price_as_raw).map_err(|e| e.to_string())?;
    let prices = load_prices(&prices_file).map_err(|e| e.to_string())?;
    let records = read_log(&jsonl).map_err(|e| e.to_string())?;
    let summary = calculate_costs(
        &records,
        &prices,
        if overrides.is_empty() {
            None
        } else {
            Some(&overrides)
        },
    );
    println!("{}", format_cost_report(&summary));
    Ok(())
}

fn main() -> ExitCode {
    let args: Vec<String> = env::args().skip(1).collect();
    if args.is_empty() || matches!(args[0].as_str(), "-h" | "--help") {
        println!("{}", usage());
        return ExitCode::SUCCESS;
    }
    let result = match args[0].as_str() {
        "parse" => run_parse(&args[1..]),
        "cost" => run_cost(&args[1..]),
        other => Err(format!("Unknown command: {other}\n\n{}", usage())),
    };
    match result {
        Ok(()) => ExitCode::SUCCESS,
        Err(msg) => {
            eprintln!("Error: {msg}");
            ExitCode::FAILURE
        }
    }
}

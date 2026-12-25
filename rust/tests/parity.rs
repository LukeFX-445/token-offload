//! Integration and parity tests for `token-offload-core`.

use std::collections::HashMap;
use std::path::PathBuf;
use std::process::Command;

use token_offload_core::{
    calculate_costs, format_cost_report, load_build_plan, load_prices, parse_build_plan,
    parse_price_as, read_log, LogRecord,
};

const VALID_BUILD_PLAN: &str = r#"# Build plan

## Step: S1
- **ID:** S1
- **Goal:** Create a greeting module
- **Target file(s):** hello.py
- **Spec:** Write a function greet(name) that returns Hello, name.
- **Dependencies:** none
- **Tier:** daily

## Step: S2
- **ID:** S2
- **Goal:** Add a CLI wrapper
- **Target file(s):**
  - cli.py
- **Spec:** Import greet and print greet("world") when run as main.
  Keep the script short.
- **Dependencies:** S1
- **Tier:** heavy
- **REVIEW:** true
"#;

fn repo_root() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .parent()
        .expect("rust/ has repo root parent")
        .to_path_buf()
}

#[test]
fn parses_example_csv_stats_cli_plan() {
    let plan_path = repo_root().join("examples/csv-stats-cli/project-files/build-plan.md");
    let plan = load_build_plan(&plan_path).expect("example plan should parse");
    let order: Vec<&str> = plan
        .ordered_steps
        .iter()
        .map(|s| s.step_id.as_str())
        .collect();
    assert_eq!(order, vec!["S1", "S2", "S3", "S4", "S5", "S6"]);
    assert_eq!(plan.steps[0].tier, "daily");
    assert!(!plan.steps[0].review);
    assert_eq!(plan.steps[1].tier, "heavy");
    assert!(plan.steps[1].review);
    assert_eq!(plan.steps[4].tier, "prose");
}

#[test]
fn parses_valid_build_plan_fields_and_order() {
    let plan = parse_build_plan(VALID_BUILD_PLAN).expect("valid plan should parse");
    let ids: Vec<&str> = plan.steps.iter().map(|s| s.step_id.as_str()).collect();
    assert_eq!(ids, vec!["S1", "S2"]);
    let s1 = &plan.steps[0];
    assert_eq!(s1.goal, "Create a greeting module");
    assert_eq!(s1.target_files, vec!["hello.py"]);
    assert!(s1.spec.contains("greet(name)"));
    assert!(s1.dependencies.is_empty());
    assert_eq!(s1.tier, "daily");
    assert!(!s1.review);

    let s2 = &plan.steps[1];
    assert_eq!(s2.target_files, vec!["cli.py"]);
    assert_eq!(s2.dependencies, vec!["S1"]);
    assert_eq!(s2.tier, "heavy");
    assert!(s2.review);
    assert!(s2.spec.contains("Keep the script short."));
}

#[test]
fn supports_unbolded_and_plain_field_labels() {
    let text = "## Step: A1
ID: A1
Goal: Write notes
Target file(s): notes.md
Spec: Create a short markdown note.
Dependencies: []
Tier: prose
REVIEW: yes
";
    let plan = parse_build_plan(text).expect("plain labels should parse");
    let step = &plan.steps[0];
    assert_eq!(step.step_id, "A1");
    assert!(step.dependencies.is_empty());
    assert!(step.review);
    assert_eq!(step.tier, "prose");
}

#[test]
fn topological_sort_preserves_document_order_on_ties() {
    let text = "## Step: S3
- **ID:** S3
- **Goal:** Independent later step listed first
- **Target file(s):** c.py
- **Spec:** Write c.py
- **Dependencies:** none
- **Tier:** daily

## Step: S1
- **ID:** S1
- **Goal:** Root step
- **Target file(s):** a.py
- **Spec:** Write a.py
- **Dependencies:** none
- **Tier:** daily

## Step: S2
- **ID:** S2
- **Goal:** Depends on S1
- **Target file(s):** b.py
- **Spec:** Write b.py
- **Dependencies:** S1
- **Tier:** daily
";
    let plan = parse_build_plan(text).expect("plan should parse");
    let order: Vec<&str> = plan
        .ordered_steps
        .iter()
        .map(|s| s.step_id.as_str())
        .collect();
    assert_eq!(order, vec!["S3", "S1", "S2"]);
}

#[test]
fn missing_required_fields_are_rejected() {
    let base_lines = [
        "## Step: S1",
        "- **ID:** S1",
        "- **Goal:** Do work",
        "- **Target file(s):** out.py",
        "- **Spec:** Implement out.py",
        "- **Dependencies:** none",
        "- **Tier:** daily",
    ];
    for field in [
        "ID",
        "Goal",
        "Target file(s)",
        "Spec",
        "Dependencies",
        "Tier",
    ] {
        let marker = format!("**{field}:**");
        let text = base_lines
            .iter()
            .filter(|line| !line.contains(&marker))
            .copied()
            .collect::<Vec<_>>()
            .join("\n");
        let err = parse_build_plan(&text).expect_err("missing field must fail");
        assert!(err.message.contains("S1"), "err={err}");
        assert!(err.message.contains(field), "err={err}");
    }
}

#[test]
fn empty_required_fields_are_rejected() {
    let base = "## Step: S1
- **ID:** S1
- **Goal:** Do work
- **Target file(s):** out.py
- **Spec:** Implement out.py
- **Dependencies:** none
- **Tier:** daily
";
    for (needle, replacement) in [
        ("- **Goal:** Do work", "- **Goal:** "),
        ("- **Target file(s):** out.py", "- **Target file(s):** "),
        ("- **Spec:** Implement out.py", "- **Spec:** "),
        ("- **Tier:** daily", "- **Tier:** "),
    ] {
        let text = base.replace(needle, replacement);
        let err = parse_build_plan(&text).expect_err("empty field must fail");
        assert!(err.message.contains("S1"), "err={err}");
    }
}

#[test]
fn invalid_tier_duplicate_id_unknown_dep_cycle_empty_and_unsafe_paths_are_rejected() {
    let bad_tier = VALID_BUILD_PLAN.replacen("Tier:** daily", "Tier:** cheap", 1);
    let err = parse_build_plan(&bad_tier).unwrap_err();
    assert!(err.message.to_lowercase().contains("tier"), "err={err}");

    let dup = VALID_BUILD_PLAN
        .replace("## Step: S2", "## Step: S1")
        .replace("- **ID:** S2", "- **ID:** S1");
    let err = parse_build_plan(&dup).unwrap_err();
    assert!(
        err.message.to_lowercase().contains("duplicate"),
        "err={err}"
    );

    let unknown_dep = VALID_BUILD_PLAN.replace("Dependencies:** S1", "Dependencies:** S9");
    let err = parse_build_plan(&unknown_dep).unwrap_err();
    assert!(err.message.to_lowercase().contains("unknown"), "err={err}");

    let cycle = "## Step: S1
- **ID:** S1
- **Goal:** First
- **Target file(s):** a.py
- **Spec:** Write a.py
- **Dependencies:** S2
- **Tier:** daily

## Step: S2
- **ID:** S2
- **Goal:** Second
- **Target file(s):** b.py
- **Spec:** Write b.py
- **Dependencies:** S1
- **Tier:** daily
";
    let err = parse_build_plan(cycle).unwrap_err();
    assert!(err.message.to_lowercase().contains("cycle"), "err={err}");

    let err = parse_build_plan("# Just a title\n").unwrap_err();
    assert!(err.message.to_lowercase().contains("empty"), "err={err}");

    for target in [
        "/abs/path.py",
        "../secret.py",
        "foo/../../etc/passwd",
        "C:\\Windows\\x.py",
    ] {
        let text = VALID_BUILD_PLAN.replacen("hello.py", target, 1);
        let err = parse_build_plan(&text).unwrap_err();
        assert!(
            err.message.to_lowercase().contains("unsafe"),
            "target={target}, err={err}"
        );
    }

    let mismatch = VALID_BUILD_PLAN.replacen("- **ID:** S1", "- **ID:** SX", 1);
    let err = parse_build_plan(&mismatch).unwrap_err();
    assert!(err.message.contains("ID"), "err={err}");
}

fn make_record(
    step_id: &str,
    tier: &str,
    model: &str,
    prompt_tokens: u64,
    completion_tokens: u64,
) -> LogRecord {
    LogRecord {
        step_id: step_id.to_string(),
        tier: tier.to_string(),
        model: model.to_string(),
        prompt_tokens,
        completion_tokens,
        latency_ms: 1,
        status: "pass".to_string(),
        attempt: 1,
        timestamp: "2026-12-23T18:00:00Z".to_string(),
    }
}

#[test]
fn cost_maths_canonical_alias_local_unknown_and_price_as() {
    let prices = load_prices(&repo_root().join("prices.yaml")).expect("prices.yaml should load");
    let records = vec![
        make_record(
            "S1",
            "heavy",
            "Qwen3-Coder-480B-A35B-Instruct",
            1_000_000,
            1_000_000,
        ),
        make_record(
            "S2",
            "daily",
            "qwen/qwen3-coder-30b-a3b-instruct",
            2_000_000,
            500_000,
        ),
        make_record(
            "S3",
            "daily",
            "ollama/qwen2.5-coder:7b",
            9_000_000,
            9_000_000,
        ),
        make_record("S4", "prose", "totally-unknown-model", 1_000, 1_000),
    ];
    let summary = calculate_costs(&records, &prices, None);
    assert!((summary.rows[0].cost_usd.unwrap() - 1.30).abs() < 1e-9);
    assert!((summary.rows[1].cost_usd.unwrap() - 0.60).abs() < 1e-9);
    assert!((summary.rows[2].cost_usd.unwrap() - 0.0).abs() < 1e-9);
    assert!(summary.rows[2].local);
    assert!(summary.rows[3].cost_usd.is_none());
    assert!(summary.rows[3].unknown);
    assert!((summary.total_usd - 1.90).abs() < 1e-9);
    assert_eq!(summary.warnings.len(), 1);

    let overrides = parse_price_as(&["daily=Qwen3-Coder-30B-A3B-Instruct"]).unwrap();
    let local_records = vec![make_record(
        "S1",
        " Daily ",
        "local/cpu-model",
        1_000_000,
        1_000_000,
    )];
    let projected = calculate_costs(&local_records, &prices, Some(&overrides));
    assert!((projected.rows[0].cost_usd.unwrap() - 0.75).abs() < 1e-9);
    assert_eq!(
        projected.rows[0].priced_as.as_deref(),
        Some("Qwen3-Coder-30B-A3B-Instruct")
    );
    let report = format_cost_report(&projected);
    assert!(report.contains("priced as Qwen3-Coder-30B-A3B-Instruct"));
    assert!(report.contains("Total known cost: 0.7500 USD"));
}

#[test]
fn reads_benchmark_jsonl_and_computes_local_and_repriced_costs() {
    let root = repo_root();
    let prices = load_prices(&root.join("prices.yaml")).unwrap();
    let records = read_log(&root.join("benchmarks/2026-12-23-local-v1/run1.jsonl")).unwrap();
    assert!(!records.is_empty());

    let local_summary = calculate_costs(&records, &prices, None);
    assert!((local_summary.total_usd - 0.0).abs() < 1e-9);

    let mut overrides = HashMap::new();
    overrides.insert(
        "heavy".to_string(),
        "Qwen3-Coder-480B-A35B-Instruct".to_string(),
    );
    overrides.insert(
        "daily".to_string(),
        "Qwen3-Coder-30B-A3B-Instruct".to_string(),
    );
    overrides.insert("prose".to_string(), "Kimi-K2-Instruct".to_string());
    let projected = calculate_costs(&records, &prices, Some(&overrides));
    assert!(projected.total_usd > 0.0);
}

#[test]
fn cli_parse_and_cost_smoke() {
    let bin = env!("CARGO_BIN_EXE_token-offload-core");
    let root = repo_root();

    let parse_out = Command::new(bin)
        .arg("parse")
        .arg(root.join("examples/csv-stats-cli/project-files/build-plan.md"))
        .output()
        .expect("run parse");
    assert!(parse_out.status.success(), "{parse_out:?}");
    let stdout = String::from_utf8(parse_out.stdout).unwrap();
    let lines: Vec<&str> = stdout.lines().collect();
    assert_eq!(lines, vec!["S1", "S2", "S3", "S4", "S5", "S6"]);

    let cost_out = Command::new(bin)
        .arg("cost")
        .arg(root.join("benchmarks/2026-12-23-local-v1/run1.jsonl"))
        .arg("--prices")
        .arg(root.join("prices.yaml"))
        .output()
        .expect("run cost");
    assert!(cost_out.status.success(), "{cost_out:?}");
    let cost_stdout = String::from_utf8(cost_out.stdout).unwrap();
    assert!(cost_stdout.contains("Total known cost: 0.0000 USD"));
}

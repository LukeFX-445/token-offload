//! Strict parser for `build-plan.md`, dependency validation, and deterministic topological sort.

use std::collections::{HashMap, HashSet};
use std::fs;
use std::path::Path;

use serde::{Deserialize, Serialize};
use thiserror::Error;

/// Allowed model tiers, matching Python's `VALID_TIERS`.
pub const VALID_TIERS: [&str; 3] = ["heavy", "daily", "prose"];

/// Error returned when a `build-plan.md` document is invalid.
#[derive(Debug, Error, Clone, PartialEq, Eq)]
#[error("{message}")]
pub struct PlanParseError {
    pub message: String,
}

impl PlanParseError {
    fn new(message: impl Into<String>) -> Self {
        Self {
            message: message.into(),
        }
    }
}

/// A single parsed step from `build-plan.md`.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct PlanStep {
    pub step_id: String,
    pub goal: String,
    pub target_files: Vec<String>,
    pub spec: String,
    pub dependencies: Vec<String>,
    pub tier: String,
    pub review: bool,
    pub document_index: usize,
}

/// A validated build plan containing both document-order and topologically sorted steps.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct BuildPlan {
    pub steps: Vec<PlanStep>,
    pub ordered_steps: Vec<PlanStep>,
}

/// Return `true` when `path` is a relative location without parent traversal.
pub fn is_safe_relative_path(path: &str) -> bool {
    let raw = path.trim().trim_matches('`').trim();
    if raw.is_empty() {
        return false;
    }
    if raw.starts_with('/') || raw.starts_with('\\') {
        return false;
    }
    let bytes = raw.as_bytes();
    if bytes.len() >= 3
        && bytes[0].is_ascii_alphabetic()
        && bytes[1] == b':'
        && (bytes[2] == b'/' || bytes[2] == b'\\')
    {
        return false;
    }
    if Path::new(raw).is_absolute() {
        return false;
    }
    let normalised = raw.replace('\\', "/");
    for part in normalised.split('/') {
        if part == ".." {
            return false;
        }
    }
    true
}

fn match_step_heading(line: &str) -> Option<String> {
    let rest = line.strip_prefix("##")?;
    let trimmed_ws = rest.trim_start();
    if trimmed_ws.len() == rest.len() {
        // Requires at least one whitespace character after `##`.
        return None;
    }
    if trimmed_ws.len() < 5 {
        return None;
    }
    let prefix = trimmed_ws.get(..5)?;
    if !prefix.eq_ignore_ascii_case("step:") {
        return None;
    }
    let after_colon = &trimmed_ws[5..];
    if after_colon.is_empty() {
        return None;
    }
    Some(after_colon.trim().to_string())
}

fn strip_wrapping(value: &str) -> String {
    let text = value.trim();
    if text.len() >= 4 && text.starts_with("**") && text.ends_with("**") {
        text[2..text.len() - 2].trim().to_string()
    } else {
        text.to_string()
    }
}

fn normalise_field_name(raw: &str) -> Option<&'static str> {
    let collapsed: String = raw
        .split_whitespace()
        .collect::<Vec<_>>()
        .join(" ")
        .to_ascii_lowercase();
    match collapsed.as_str() {
        "id" => Some("id"),
        "goal" => Some("goal"),
        "target file(s)" | "target files" => Some("target_files"),
        "spec" => Some("spec"),
        "dependencies" => Some("dependencies"),
        "tier" => Some("tier"),
        "review" => Some("review"),
        _ => None,
    }
}

fn match_plan_field(line: &str) -> Option<(&'static str, String)> {
    let mut s = line.trim_start();
    // Optional leading bullet: `-` or `*` followed by 1+ whitespace chars.
    if let Some(after_bullet) = s.strip_prefix('-').or_else(|| s.strip_prefix('*')) {
        let after_ws = after_bullet.trim_start();
        if after_ws.len() < after_bullet.len() {
            s = after_ws;
        }
    }
    if let Some(after_bold) = s.strip_prefix("**") {
        s = after_bold;
    }
    let colon_idx = s.find(':')?;
    let mut name_part = s[..colon_idx].trim_end();
    if let Some(stripped) = name_part.strip_suffix("**") {
        name_part = stripped;
    }
    let field_key = normalise_field_name(name_part)?;
    let mut val_part = s[colon_idx + 1..].trim_start();
    if let Some(stripped) = val_part.strip_prefix("**") {
        val_part = stripped.trim_start();
    }
    let value = strip_wrapping(val_part);
    Some((field_key, value))
}

fn match_bullet(line: &str) -> Option<&str> {
    let s = line.trim_start();
    let after_bullet = s.strip_prefix('-').or_else(|| s.strip_prefix('*'))?;
    let after_ws = after_bullet.trim_start();
    if after_ws.len() == after_bullet.len() {
        return None;
    }
    let content = after_ws.trim();
    if content.is_empty() {
        None
    } else {
        Some(content)
    }
}

fn split_sections(text: &str) -> Vec<(String, Vec<String>)> {
    let mut sections: Vec<(String, Vec<String>)> = Vec::new();
    let mut current_id: Option<String> = None;
    let mut current_lines: Vec<String> = Vec::new();

    for line in text.lines() {
        if let Some(heading_id) = match_step_heading(line) {
            if let Some(prev_id) = current_id.take() {
                sections.push((prev_id, std::mem::take(&mut current_lines)));
            }
            current_id = Some(heading_id);
            continue;
        }
        if current_id.is_some() {
            current_lines.push(line.to_string());
        }
    }
    if let Some(prev_id) = current_id {
        sections.push((prev_id, current_lines));
    }
    sections
}

fn collect_fields(lines: &[String]) -> HashMap<&'static str, Vec<String>> {
    let mut fields: HashMap<&'static str, Vec<String>> = HashMap::new();
    let mut current: Option<&'static str> = None;
    for line in lines {
        if let Some((key, value)) = match_plan_field(line) {
            current = Some(key);
            let entry = fields.entry(key).or_default();
            if !value.is_empty() {
                entry.push(value);
            }
            continue;
        }
        if let Some(key) = current {
            fields.entry(key).or_default().push(line.clone());
        }
    }
    fields
}

fn joined_text(chunks: &[String]) -> String {
    chunks.join("\n").trim().to_string()
}

fn require_field<'a>(
    fields: &'a HashMap<&'static str, Vec<String>>,
    key: &'static str,
    label: &str,
    step_id: &str,
) -> Result<&'a Vec<String>, PlanParseError> {
    fields.get(key).ok_or_else(|| {
        PlanParseError::new(format!("Step {step_id}: missing required field {label}"))
    })
}

fn parse_path_list(chunks: &[String], step_id: &str) -> Result<Vec<String>, PlanParseError> {
    let mut paths: Vec<String> = Vec::new();
    for chunk in chunks {
        let mut had_lines = false;
        for raw_line in chunk.lines() {
            had_lines = true;
            let mut line = raw_line.trim();
            if line.is_empty() {
                continue;
            }
            if let Some(bullet) = match_bullet(raw_line) {
                line = bullet;
            }
            for part in line.split(',') {
                let item = part.trim().trim_matches('`');
                if !item.is_empty() {
                    paths.push(item.to_string());
                }
            }
        }
        if !had_lines {
            let line = chunk.trim();
            if !line.is_empty() {
                for part in line.split(',') {
                    let item = part.trim().trim_matches('`');
                    if !item.is_empty() {
                        paths.push(item.to_string());
                    }
                }
            }
        }
    }
    if paths.is_empty() {
        return Err(PlanParseError::new(format!(
            "Step {step_id}: field Target file(s) is empty"
        )));
    }
    for path in &paths {
        if !is_safe_relative_path(path) {
            return Err(PlanParseError::new(format!(
                "Step {step_id}: unsafe target path '{path}' (absolute paths and '..' traversal are not allowed)"
            )));
        }
    }
    Ok(paths)
}

fn parse_dependencies(chunks: &[String], step_id: &str) -> Result<Vec<String>, PlanParseError> {
    let text = joined_text(chunks);
    if chunks.is_empty() {
        return Err(PlanParseError::new(format!(
            "Step {step_id}: missing required field Dependencies"
        )));
    }
    if text.is_empty() {
        return Err(PlanParseError::new(format!(
            "Step {step_id}: field Dependencies is empty"
        )));
    }
    let lowered = text.to_lowercase();
    if matches!(lowered.as_str(), "none" | "[]" | "n/a") {
        return Ok(Vec::new());
    }
    let mut items: Vec<String> = Vec::new();
    for chunk in chunks {
        for raw_line in chunk.lines() {
            let mut line = raw_line.trim();
            if line.is_empty() {
                continue;
            }
            if let Some(bullet) = match_bullet(raw_line) {
                line = bullet;
            }
            let lower_line = line.to_lowercase();
            if lower_line == "none" || lower_line == "[]" {
                continue;
            }
            let cleaned = line.trim_matches(|c| c == '[' || c == ']');
            for part in cleaned.split(',') {
                let item = part.trim();
                if !item.is_empty() {
                    items.push(item.to_string());
                }
            }
        }
    }
    Ok(items)
}

fn parse_review(chunks: Option<&Vec<String>>, step_id: &str) -> Result<bool, PlanParseError> {
    let Some(chunks) = chunks else {
        return Ok(false);
    };
    if chunks.is_empty() {
        return Ok(false);
    }
    let text = joined_text(chunks).to_lowercase();
    match text.as_str() {
        "" | "false" | "no" => Ok(false),
        "true" | "yes" => Ok(true),
        _ => Err(PlanParseError::new(format!(
            "Step {step_id}: field REVIEW must be true, yes, false, or no"
        ))),
    }
}

/// Parse and validate a `build-plan.md` document from text.
pub fn parse_build_plan(text: &str) -> Result<BuildPlan, PlanParseError> {
    let sections = split_sections(text);
    if sections.is_empty() {
        return Err(PlanParseError::new(
            "Empty plan: no '## Step: <ID>' sections found",
        ));
    }

    let mut steps: Vec<PlanStep> = Vec::with_capacity(sections.len());
    let mut seen: HashMap<String, usize> = HashMap::new();

    for (index, (heading_id, lines)) in sections.into_iter().enumerate() {
        if heading_id.is_empty() {
            return Err(PlanParseError::new(
                "Empty plan: step heading is missing an ID",
            ));
        }
        let fields = collect_fields(&lines);
        let id_chunks = require_field(&fields, "id", "ID", &heading_id)?;
        let step_id = joined_text(id_chunks);
        if step_id.is_empty() {
            return Err(PlanParseError::new(format!(
                "Step {heading_id}: field ID is empty"
            )));
        }
        if step_id != heading_id {
            return Err(PlanParseError::new(format!(
                "Step {heading_id}: field ID '{step_id}' does not match heading '{heading_id}'"
            )));
        }
        if seen.contains_key(&step_id) {
            return Err(PlanParseError::new(format!("Duplicate step ID {step_id}")));
        }
        seen.insert(step_id.clone(), index);

        let goal = joined_text(require_field(&fields, "goal", "Goal", &step_id)?);
        if goal.is_empty() {
            return Err(PlanParseError::new(format!(
                "Step {step_id}: field Goal is empty"
            )));
        }

        let target_chunks = require_field(&fields, "target_files", "Target file(s)", &step_id)?;
        if joined_text(target_chunks).is_empty() {
            return Err(PlanParseError::new(format!(
                "Step {step_id}: field Target file(s) is empty"
            )));
        }
        let target_files = parse_path_list(target_chunks, &step_id)?;

        let spec = joined_text(require_field(&fields, "spec", "Spec", &step_id)?);
        if spec.is_empty() {
            return Err(PlanParseError::new(format!(
                "Step {step_id}: field Spec is empty"
            )));
        }

        let dep_chunks = require_field(&fields, "dependencies", "Dependencies", &step_id)?;
        let dependencies = parse_dependencies(dep_chunks, &step_id)?;

        let tier = joined_text(require_field(&fields, "tier", "Tier", &step_id)?).to_lowercase();
        if tier.is_empty() {
            return Err(PlanParseError::new(format!(
                "Step {step_id}: field Tier is empty"
            )));
        }
        if !VALID_TIERS.contains(&tier.as_str()) {
            return Err(PlanParseError::new(format!(
                "Step {step_id}: invalid tier '{tier}'; expected one of {}",
                VALID_TIERS.join(", ")
            )));
        }

        let review = parse_review(fields.get("review"), &step_id)?;
        steps.push(PlanStep {
            step_id,
            goal,
            target_files,
            spec,
            dependencies,
            tier,
            review,
            document_index: index,
        });
    }

    let known: HashSet<&str> = steps.iter().map(|s| s.step_id.as_str()).collect();
    for step in &steps {
        for dep in &step.dependencies {
            if !known.contains(dep.as_str()) {
                return Err(PlanParseError::new(format!(
                    "Step {}: unknown dependency '{dep}'",
                    step.step_id
                )));
            }
        }
    }

    let ordered_steps = topological_sort(&steps)?;
    Ok(BuildPlan {
        steps,
        ordered_steps,
    })
}

/// Return a deterministic topological order, preserving document order on ties.
pub fn topological_sort(steps: &[PlanStep]) -> Result<Vec<PlanStep>, PlanParseError> {
    let by_id: HashMap<&str, &PlanStep> = steps.iter().map(|s| (s.step_id.as_str(), s)).collect();
    let mut remaining: HashMap<&str, HashSet<&str>> = steps
        .iter()
        .map(|s| {
            let deps: HashSet<&str> = s.dependencies.iter().map(|d| d.as_str()).collect();
            (s.step_id.as_str(), deps)
        })
        .collect();

    let mut ordered: Vec<PlanStep> = Vec::with_capacity(steps.len());
    while !remaining.is_empty() {
        let mut ready: Vec<&PlanStep> = remaining
            .iter()
            .filter(|(_, deps)| deps.is_empty())
            .filter_map(|(step_id, _)| by_id.get(step_id).copied())
            .collect();
        if ready.is_empty() {
            let mut cycle_ids: Vec<&str> = remaining.keys().copied().collect();
            cycle_ids.sort_unstable();
            return Err(PlanParseError::new(format!(
                "Dependency cycle detected among steps: {}",
                cycle_ids.join(", ")
            )));
        }
        ready.sort_by_key(|step| step.document_index);
        let chosen = ready[0];
        ordered.push(chosen.clone());
        let chosen_id = chosen.step_id.as_str();
        remaining.remove(chosen_id);
        for deps in remaining.values_mut() {
            deps.remove(chosen_id);
        }
    }
    Ok(ordered)
}

/// Load and parse a `build-plan.md` file from disk.
pub fn load_build_plan(path: &Path) -> Result<BuildPlan, PlanParseError> {
    if !path.is_file() {
        return Err(PlanParseError::new(format!(
            "Build plan not found: {}",
            path.display()
        )));
    }
    let text = fs::read_to_string(path).map_err(|err| {
        PlanParseError::new(format!(
            "Failed to read build plan {}: {err}",
            path.display()
        ))
    })?;
    parse_build_plan(&text)
}

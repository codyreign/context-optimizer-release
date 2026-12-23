//! Experimental reversible line references for authorized observations only.
//! No semantic pruning, marker parsing, or reference chains.
use serde_json::{json, Value};
use std::collections::HashMap;
const MAX_LINES: usize = 8192;
const MAX_BYTES: usize = 2 * 1024 * 1024;
const MAX_COMPARISONS: usize = 250_000;
const MIN_RUN: usize = 3;

pub struct Delta {
    pub rendered: String,
    pub segments: Vec<Value>,
}

fn reserved(s: &str) -> bool {
    s.contains("[ctx-lines") || s.contains("[Context Optimizer")
}
fn pinned(s: &str) -> bool {
    let t = s.to_ascii_lowercase();
    [
        "error",
        "failed",
        "failure",
        "warning",
        "panic",
        "traceback",
        "exception",
        "denied",
        "permission",
        "exit code",
        "exit status",
        "test result",
        "assert",
        "unresolved",
    ]
    .iter()
    .any(|m| t.contains(m))
}
fn header(target: &str) -> String {
    format!("[Context Optimizer: exact line delta from earlier observation {target}. Unchanged line ranges use one-based inclusive indexes; changed and protected lines appear below. Restore original if needed.]\n")
}
fn reference(target: &str, first: usize, last: usize) -> String {
    format!("[ctx-lines {target} {}..{last} unchanged]\n", first + 1)
}

pub fn project(target: &str, previous: &str, current: &str) -> Option<Delta> {
    if !super::valid_id(target)
        || previous.len() > MAX_BYTES
        || current.len() > MAX_BYTES
        || previous == current
        || reserved(previous)
        || reserved(current)
    {
        return None;
    }
    let old: Vec<&str> = previous.split_inclusive('\n').collect();
    let new: Vec<&str> = current.split_inclusive('\n').collect();
    if old.len() > MAX_LINES || new.len() > MAX_LINES {
        return None;
    }
    let mut positions: HashMap<&str, Vec<usize>> = HashMap::new();
    for (i, line) in old.iter().enumerate() {
        if !pinned(line) {
            let found = positions.entry(line).or_default();
            if found.len() < 32 {
                found.push(i)
            }
        }
    }
    let old_pinned: Vec<_> = old.iter().map(|s| pinned(s)).collect();
    let new_pinned: Vec<_> = new.iter().map(|s| pinned(s)).collect();
    let mut rendered = header(target);
    let mut segments = Vec::new();
    let mut literal = String::new();
    let mut i = 0usize;
    let mut comparisons = 0usize;
    let mut copies = 0usize;
    while i < new.len() {
        let mut best = (0usize, 0usize);
        if !new_pinned[i] {
            if let Some(matches) = positions.get(new[i]) {
                for &start in matches {
                    let mut len = 0usize;
                    while start + len < old.len() && i + len < new.len() {
                        comparisons += 1;
                        if comparisons > MAX_COMPARISONS {
                            return None;
                        }
                        if old[start + len] != new[i + len]
                            || old_pinned[start + len]
                            || new_pinned[i + len]
                        {
                            break;
                        }
                        len += 1;
                    }
                    if len > best.1 {
                        best = (start, len)
                    }
                }
            }
        }
        let (start, len) = best;
        let range = reference(target, start, start + len);
        let copied_bytes: usize = new[i..i + len].iter().map(|s| s.len()).sum();
        if len >= MIN_RUN && copied_bytes > range.len() + 16 {
            if !literal.is_empty() {
                rendered.push_str(&literal);
                segments.push(json!({"literal":std::mem::take(&mut literal)}));
            }
            rendered.push_str(&range);
            segments.push(json!({"first":start,"end":start+len}));
            copies += 1;
            i += len;
        } else {
            literal.push_str(new[i]);
            i += 1;
        }
    }
    if !literal.is_empty() {
        rendered.push_str(&literal);
        segments.push(json!({"literal":literal}));
    }
    if copies == 0 || rendered.len() >= current.len() {
        return None;
    }
    Some(Delta { rendered, segments })
}

/// Validate receipt shape, recreate the displayed delta and the exact raw original.
/// The host must also verify both source and target digests; this routine rejects
/// malformed ranges, mixed segment fields, protected-line copies and marker collisions.
pub fn reconstruct(
    target: &str,
    previous: &str,
    segments: &[Value],
) -> Result<(String, String), &'static str> {
    if !super::valid_id(target)
        || previous.len() > MAX_BYTES
        || reserved(previous)
        || segments.len() > MAX_LINES
    {
        return Err("invalid_delta");
    }
    let old: Vec<&str> = previous.split_inclusive('\n').collect();
    if old.len() > MAX_LINES {
        return Err("invalid_delta");
    }
    let mut rendered = header(target);
    let mut raw = String::new();
    let mut copies = 0usize;
    for segment in segments {
        let obj = segment.as_object().ok_or("invalid_delta_segment")?;
        if obj.len() == 1 {
            let text = obj
                .get("literal")
                .and_then(Value::as_str)
                .ok_or("invalid_literal")?;
            if reserved(text) {
                return Err("invalid_literal");
            }
            if raw.len().saturating_add(text.len()) > MAX_BYTES {
                return Err("delta_limit");
            }
            rendered.push_str(text);
            raw.push_str(text);
        } else if obj.len() == 2 {
            let first = obj
                .get("first")
                .and_then(Value::as_u64)
                .and_then(|n| usize::try_from(n).ok())
                .ok_or("invalid_range")?;
            let end = obj
                .get("end")
                .and_then(Value::as_u64)
                .and_then(|n| usize::try_from(n).ok())
                .ok_or("invalid_range")?;
            let span = old.get(first..end).ok_or("invalid_range")?;
            if span.len() < MIN_RUN || span.iter().any(|line| pinned(line)) {
                return Err("invalid_range");
            }
            for line in span {
                if raw.len().saturating_add(line.len()) > MAX_BYTES {
                    return Err("delta_limit");
                }
                raw.push_str(line);
            }
            rendered.push_str(&reference(target, first, end));
            copies += 1;
        } else {
            return Err("invalid_delta_segment");
        }
        if rendered.len() > MAX_BYTES {
            return Err("delta_limit");
        }
    }
    if copies == 0 {
        return Err("invalid_delta");
    }
    Ok((rendered, raw))
}

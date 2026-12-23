//! Conservative, opt-in, reversible exact-observation deduplication.
//! Host authority and eligibility must be supplied outside agent-controlled text.
pub mod archive;
pub mod delta;
pub mod discovery;
pub mod mask;
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::collections::{HashMap, HashSet};

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Strategy {
    ExactOnly,
    ExactAndLineDelta,
}

const MIN_CONTENT_BYTES: usize = 256;
const MAX_RECORDS: usize = 16_384;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Mode {
    /// Research preview, exact serialized bytes only. Not model-token evidence.
    BytePreview,
    /// Do not change anything unless an exact host counter is supplied.
    Strict,
}

#[derive(Clone)]
pub struct Plan {
    pub request: Value,
    pub references: Vec<Value>,
    pub metrics: Value,
}

pub fn digest(s: &str) -> String {
    format!("{:x}", Sha256::digest(s.as_bytes()))
}

fn valid_id(s: &str) -> bool {
    !s.is_empty()
        && s.len() <= 64
        && s.bytes()
            .all(|c| c.is_ascii_alphanumeric() || matches!(c, b'-' | b'_'))
}

fn messages(request: &Value) -> Option<&Vec<Value>> {
    request.as_object()?.get("messages")?.as_array()
}

fn content(m: &Value) -> Option<&str> {
    m.get("content")?.as_str()
}

fn id(m: &Value) -> Option<&str> {
    m.get("id")?.as_str().filter(|s| valid_id(s))
}

fn call_id(m: &Value) -> Option<&str> {
    m.get("tool_call_id")?.as_str().filter(|s| valid_id(s))
}

fn marker(target: &str) -> String {
    format!("[Context Optimizer: exact duplicate of tool observation {target}; its complete original content is in that earlier message. Restore if needed.]")
}

fn bytes(request: &Value) -> usize {
    // Serialization of the normalized request, not provider-specific wire usage.
    serde_json::to_vec(request)
        .expect("JSON Value serializes")
        .len()
}

fn same_metadata(a: &Value, b: &Value) -> bool {
    let (Some(a), Some(b)) = (a.as_object(), b.as_object()) else {
        return false;
    };
    let ignore = |key: &str| matches!(key, "id" | "tool_call_id" | "content");
    a.iter()
        .filter(|(k, _)| !ignore(k))
        .all(|(k, v)| b.get(k) == Some(v))
        && b.keys().filter(|k| !ignore(k)).all(|k| a.contains_key(k))
}
fn eligibility(m: &Value, allowed: &HashSet<String>) -> bool {
    let Some(i) = id(m) else {
        return false;
    };
    allowed.contains(i)
        && call_id(m).is_some()
        && m.get("role").and_then(Value::as_str) == Some("tool")
        && m.get("source").and_then(Value::as_str).is_some_and(|s| !s.is_empty() && s.len() <= 256)
        && m.get("protected") == Some(&Value::Bool(false))
        && content(m).is_some_and(|s| s.len() >= MIN_CONTENT_BYTES)
        // Any unknown fields, mixed content, or additional authority flags are pinned.
        && m.as_object().is_some_and(|o| o.keys().all(|k| matches!(k.as_str(),
            "id" | "tool_call_id" | "role" | "source" | "protected" | "content")))
}

fn candidate(
    request: &Value,
    allowed: &HashSet<String>,
    strategy: Strategy,
) -> (Value, Vec<Value>, &'static str) {
    let Some(records) = messages(request) else {
        return (request.clone(), vec![], "unsupported_shape");
    };
    if records.len() > MAX_RECORDS {
        return (request.clone(), vec![], "record_limit");
    }
    let mut ids = HashSet::new();
    let mut calls = HashSet::new();
    for m in records {
        let Some(i) = id(m) else {
            return (request.clone(), vec![], "invalid_or_missing_id");
        };
        if !ids.insert(i) {
            return (request.clone(), vec![], "duplicate_id");
        }
        if m.get("role").and_then(Value::as_str) == Some("tool") {
            let Some(c) = call_id(m) else {
                return (request.clone(), vec![], "invalid_call_id");
            };
            if !calls.insert(c) {
                return (request.clone(), vec![], "duplicate_call_id");
            }
        }
    }
    let mut seen: HashMap<(&str, &str), Vec<usize>> = HashMap::new();
    let mut full: HashMap<&str, Vec<usize>> = HashMap::new();
    let mut next = request.clone();
    let mut refs = Vec::new();
    for (idx, m) in records.iter().enumerate() {
        if !eligibility(m, allowed) {
            continue;
        }
        let Some(body) = content(m) else {
            continue;
        };
        let source = m["source"].as_str().unwrap();
        let key = (source, body);
        let earlier = seen.get(&key).and_then(|is| {
            is.iter()
                .copied()
                .find(|&first| same_metadata(&records[first], m))
        });
        if let Some(first) = earlier {
            let target = id(&records[first]).unwrap();
            let replacement = marker(target);
            if replacement.len() < body.len() {
                next["messages"][idx]["content"] = Value::String(replacement);
                refs.push(json!({"id":id(m).unwrap(),"target":target,"sha256":digest(body)}));
                continue;
            }
        }
        if strategy == Strategy::ExactAndLineDelta {
            let best = full.get(source).and_then(|indices| {
                indices
                    .iter()
                    .rev()
                    .filter_map(|&first| {
                        let prior = &records[first];
                        if !same_metadata(prior, m) {
                            return None;
                        }
                        let target = id(prior)?;
                        let raw = content(prior)?;
                        delta::project(target, raw, body).map(|d| (first, d))
                    })
                    .min_by_key(|(_, d)| d.rendered.len())
            });
            if let Some((first, d)) = best {
                let target = id(&records[first]).unwrap();
                let source_raw = content(&records[first]).unwrap();
                refs.push(
                    json!({"kind":"line_delta","id":id(m).unwrap(),"target":target,
                    "sha256":digest(body),"source_sha256":digest(source_raw),
                    "rendered_sha256":digest(&d.rendered),"segments":d.segments}),
                );
                next["messages"][idx]["content"] = Value::String(d.rendered);
                continue;
            }
        }
        // Only fully retained observations can become reference targets. No nested references.
        seen.entry(key).or_default().push(idx);
        let recent = full.entry(source).or_default();
        recent.push(idx);
        if recent.len() > 4 {
            recent.remove(0);
        }
    }
    (next, refs, "candidate")
}
/// Pass the entire normalized request. In strict mode the caller must supply a counter which
/// counts its actual complete provider request, including adapter-added instructions, handles,
/// schema and protocol framing. A missing/failed counter leaves the original unchanged.
/// No automatic claims of semantic equivalence; this is an offline research candidate.
pub type ExactCounter<'a> = dyn Fn(&Value) -> Option<u64> + 'a;

pub fn optimize(
    request: &Value,
    allowed: &HashSet<String>,
    mode: Mode,
    counter: Option<&ExactCounter<'_>>,
) -> Plan {
    optimize_with_strategy(request, allowed, mode, counter, Strategy::ExactOnly)
}

pub fn optimize_with_strategy(
    request: &Value,
    allowed: &HashSet<String>,
    mode: Mode,
    counter: Option<&ExactCounter<'_>>,
    strategy: Strategy,
) -> Plan {
    let baseline_bytes = bytes(request);
    let baseline_tokens = if mode == Mode::Strict {
        counter.and_then(|c| c(request))
    } else {
        None
    };
    let (mut projected, mut refs, mut reason) = if mode == Mode::Strict && baseline_tokens.is_none()
    {
        (request.clone(), vec![], "exact_counter_unavailable")
    } else {
        candidate(request, allowed, strategy)
    };
    let candidate_bytes = bytes(&projected);
    let candidate_tokens = if mode == Mode::Strict && baseline_tokens.is_some() {
        counter.and_then(|c| c(&projected))
    } else {
        None
    };
    let acceptable = if mode == Mode::Strict {
        baseline_tokens
            .zip(candidate_tokens)
            .is_some_and(|(base, new)| new < base)
    } else {
        candidate_bytes < baseline_bytes
    };
    if refs.is_empty() {
        if reason == "candidate" {
            reason = "no_eligible_duplicate";
        }
    } else if !acceptable {
        projected = request.clone();
        refs.clear();
        reason = "no_verified_savings";
    } else {
        reason = if mode == Mode::Strict {
            "exact_counter_verified"
        } else {
            "byte_preview_only"
        };
    }
    let output_bytes = bytes(&projected);
    let output_tokens = if refs.is_empty() {
        baseline_tokens
    } else {
        candidate_tokens
    };
    let token_saved = baseline_tokens
        .zip(output_tokens)
        .map(|(b, o)| b.saturating_sub(o));
    Plan {
        request: projected,
        metrics: json!({
            "mode": if mode == Mode::Strict { "strict" } else { "byte_preview" },
            "reason": reason, "baseline_bytes": baseline_bytes, "emitted_bytes": output_bytes,
            "bytes_saved": baseline_bytes.saturating_sub(output_bytes),
            "baseline_tokens": baseline_tokens, "emitted_tokens": output_tokens,
            "tokens_saved": token_saved, "references": refs.len(),
            "token_count_verified_by_host": mode == Mode::Strict && baseline_tokens.is_some(),
            "strategy": if strategy == Strategy::ExactOnly { "exact_only" } else { "exact_and_line_delta" },
            "semantic_quality_verified": false
        }),
        references: refs,
    }
}

/// Restore candidate payloads using a retained earlier observation and integrity checks.
/// Input plan is local host data; the digest detects corruption, not malicious replacement of
/// both a record and its untrusted receipt. Store trusted receipts in a protected host process.
pub fn restore(request: &Value, refs: &[Value]) -> Result<Value, &'static str> {
    let records = messages(request).ok_or("unsupported_shape")?;
    if records.len() > MAX_RECORDS || refs.len() > records.len() {
        return Err("record_limit");
    }
    let mut indices = HashMap::new();
    for (idx, m) in records.iter().enumerate() {
        let i = id(m).ok_or("invalid_id")?;
        if indices.insert(i, idx).is_some() {
            return Err("duplicate_id");
        }
    }
    let mut seen_refs = HashSet::new();
    for r in refs {
        let i = r
            .get("id")
            .and_then(Value::as_str)
            .filter(|s| valid_id(s))
            .ok_or("invalid_reference")?;
        if !seen_refs.insert(i) {
            return Err("duplicate_reference");
        }
    }
    let mut out = request.clone();
    for r in refs {
        let i = r["id"].as_str().ok_or("invalid_reference")?;
        let target = r
            .get("target")
            .and_then(Value::as_str)
            .filter(|s| valid_id(s))
            .ok_or("invalid_target")?;
        if seen_refs.contains(target) {
            return Err("nested_reference");
        }
        let idx = *indices.get(i).ok_or("missing_id")?;
        let first = *indices.get(target).ok_or("missing_target")?;
        if first >= idx {
            return Err("target_not_earlier");
        }
        let m = &records[idx];
        let original = &records[first];
        if m.get("role").and_then(Value::as_str) != Some("tool")
            || original.get("role").and_then(Value::as_str) != Some("tool")
            || m.get("protected") != Some(&Value::Bool(false))
            || original.get("protected") != Some(&Value::Bool(false))
            || !same_metadata(m, original)
            || call_id(m).is_none()
            || call_id(original).is_none()
        {
            return Err("invalid_reference_metadata");
        }
        let raw = content(original).ok_or("missing_content")?;
        let mut restored = raw.to_owned();
        match r.get("kind").and_then(Value::as_str) {
            None => {
                if content(m) != Some(marker(target).as_str()) {
                    return Err("invalid_reference_metadata");
                }
            }
            Some("line_delta") => {
                if r.get("source_sha256").and_then(Value::as_str) != Some(digest(raw).as_str()) {
                    return Err("integrity_mismatch");
                }
                let segments = r
                    .get("segments")
                    .and_then(Value::as_array)
                    .ok_or("invalid_delta")?;
                let (rendered, decoded) = delta::reconstruct(target, raw, segments)?;
                if content(m) != Some(rendered.as_str())
                    || r.get("rendered_sha256").and_then(Value::as_str)
                        != Some(digest(&rendered).as_str())
                {
                    return Err("integrity_mismatch");
                }
                restored = decoded;
            }
            Some(_) => return Err("unknown_reference_kind"),
        }
        if r.get("sha256").and_then(Value::as_str) != Some(digest(&restored).as_str()) {
            return Err("integrity_mismatch");
        }
        out["messages"][idx]["content"] = Value::String(restored);
    }
    Ok(out)
}

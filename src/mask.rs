//! Explicit host-confirmed stale observation masking; never guesses relevance.
//! Research preview: exact archive required. Unknown, failed, recent and protected
//! observations are preserved. This API does not install an agent hook.
use crate::{
    archive::{Archive, Locator},
    bytes, call_id, content, digest, eligibility, id, messages,
};
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::collections::HashSet;

pub struct MaskReceipt {
    pub id: String,
    pub locator: Locator,
}
pub struct MaskPlan {
    pub request: Value,
    pub receipts: Vec<MaskReceipt>,
    pub metrics: Value,
}

fn marker(id: &str, sha256: &str) -> String {
    format!("[Context Optimizer: archived stale observation {id} (SHA256 {sha256}); exact original is available via authorized session recall.]")
}
// A SHA-256 digest is always 64 lowercase hex characters. Measure the exact
// ASCII marker width before committing immutable evidence to the archive.
fn capture_mask_candidate(
    id: &str,
    raw: &str,
    archive: &mut Archive,
    metadata_sha256: [u8; 32],
) -> Option<(String, Locator)> {
    let placeholder_digest = "0000000000000000000000000000000000000000000000000000000000000000";
    if marker(id, placeholder_digest).len() >= raw.len() {
        return None;
    }
    let locator = archive
        .capture_mask(id, raw.as_bytes(), metadata_sha256)
        .ok()?;
    Some((marker(&locator.id, &locator.sha256), locator))
}

// Only the exact Cargo success-summary grammar from the trusted test source may
// exempt "0 failed". Extra text, nonzero failures and malformed fields stay pinned.
fn cargo_success_summary(line: &str) -> bool {
    let Some(mut rest) = line.strip_prefix("test result: ok. ") else {
        return false;
    };
    let digits = |s: &str| !s.is_empty() && s.bytes().all(|b| b.is_ascii_digit());
    for suffix in [
        " passed; ",
        " ignored; ",
        " measured; ",
        " filtered out; finished in ",
    ] {
        let Some((count, next)) = rest.split_once(suffix) else {
            return false;
        };
        if !digits(count) {
            return false;
        }
        rest = next;
        if suffix == " passed; " {
            let Some(next) = rest.strip_prefix("0 failed; ") else {
                return false;
            };
            rest = next;
        }
    }
    let Some((seconds, hundredths)) = rest.strip_suffix('s').and_then(|s| s.split_once('.')) else {
        return false;
    };
    digits(seconds) && hundredths.len() == 2 && digits(hundredths)
}

fn critical_text(text: &str, test_source: bool) -> bool {
    text.lines().any(|line| {
        if test_source && cargo_success_summary(line) {
            return false;
        }
        let t = line.to_ascii_lowercase();
        if test_source && t.trim_start().starts_with("test result:") {
            return true;
        }
        [
            "error[",
            "error:",
            "failed",
            "failure",
            "warning:",
            "panic",
            "traceback",
            "denied",
            "exception",
            "permission",
            "exit code",
            "exit status",
            "unresolved",
            "[context optimizer",
            "[ctx-lines",
        ]
        .iter()
        .any(|s| t.contains(s))
    })
}
fn validate_records(records: &[Value]) -> Result<(), &'static str> {
    let mut unique = HashSet::new();
    let mut calls = HashSet::new();
    for record in records {
        match id(record) {
            Some(i) if unique.insert(i) => {}
            _ => return Err("invalid_or_duplicate_id"),
        }
        if record.get("role").and_then(Value::as_str) == Some("tool") {
            let call = call_id(record).ok_or("invalid_call_id")?;
            if !calls.insert(call) {
                return Err("duplicate_call_id");
            }
        }
    }
    Ok(())
}

fn metadata_digest(record: &Value) -> Result<[u8; 32], &'static str> {
    let mut metadata = record.as_object().ok_or("invalid_mask_metadata")?.clone();
    metadata.remove("content");
    let normalized = serde_json::to_vec(&metadata).map_err(|_| "invalid_mask_metadata")?;
    Ok(Sha256::digest(normalized).into())
}

/// Trusted host must supply replayable IDs and separate stale IDs, not model-generated guesses.
/// `recent_tool_count` is clamped to at least two. Preview only; strict provider token and quality
/// gates must be enforced by the host before the candidate may ever be sent.
pub fn preview_mask(
    request: &Value,
    eligible: &HashSet<String>,
    stale: &HashSet<String>,
    archive: &mut Archive,
    recent_tool_count: usize,
) -> MaskPlan {
    let original_bytes = bytes(request);
    let mut next = request.clone();
    let mut receipts = Vec::new();
    let Some(records) = messages(request) else {
        return MaskPlan {
            request: next,
            receipts,
            metrics: json!({"reason":"unsupported_shape","bytes_saved":0}),
        };
    };
    if let Err(reason) = validate_records(records) {
        return MaskPlan {
            request: next,
            receipts,
            metrics: json!({"reason":reason,"bytes_saved":0}),
        };
    }
    let recent: HashSet<usize> = records
        .iter()
        .enumerate()
        .rev()
        .filter(|(_, r)| r.get("role").and_then(Value::as_str) == Some("tool"))
        .take(recent_tool_count.max(2))
        .map(|(i, _)| i)
        .collect();
    for (idx, r) in records.iter().enumerate() {
        if recent.contains(&idx) || !eligibility(r, eligible) {
            continue;
        }
        let i = id(r).unwrap();
        if !stale.contains(i) {
            continue;
        }
        let raw = content(r).unwrap();
        if critical_text(raw, r.get("source").and_then(Value::as_str) == Some("test")) {
            continue;
        }
        let Ok(metadata_sha256) = metadata_digest(r) else {
            continue;
        };
        let Some((replacement, loc)) = capture_mask_candidate(i, raw, archive, metadata_sha256)
        else {
            continue;
        };
        next["messages"][idx]["content"] = Value::String(replacement);
        receipts.push(MaskReceipt {
            id: i.to_owned(),
            locator: loc,
        });
    }
    let out = bytes(&next);
    if out >= original_bytes {
        next = request.clone();
        receipts.clear();
    }
    let final_bytes = bytes(&next);
    MaskPlan {
        request: next,
        metrics: json!({"reason":if receipts.is_empty(){"no_safe_candidate"}else{"byte_preview_only"},
        "baseline_bytes":original_bytes,"emitted_bytes":final_bytes,"bytes_saved":original_bytes.saturating_sub(final_bytes),
        "archived_records":receipts.len(),"semantic_quality_verified":false}),
        receipts,
    }
}
pub fn recover(plan: &MaskPlan, archive: &Archive) -> Result<Value, &'static str> {
    let records = messages(&plan.request).ok_or("unsupported_shape")?;
    if !plan.receipts.is_empty() {
        validate_records(records)?;
    }
    let mut out = plan.request.clone();
    let mut seen = HashSet::new();
    for receipt in &plan.receipts {
        if !seen.insert(receipt.id.as_str()) {
            return Err("duplicate_receipt");
        }
        if receipt.id != receipt.locator.id {
            return Err("wrong_locator");
        }
        let idx = records
            .iter()
            .position(|r| id(r) == Some(receipt.id.as_str()))
            .ok_or("missing_record")?;
        let r = &records[idx];
        if r.get("role").and_then(Value::as_str) != Some("tool")
            || r.get("protected") != Some(&Value::Bool(false))
            || content(r) != Some(marker(&receipt.locator.id, &receipt.locator.sha256).as_str())
        {
            return Err("invalid_mask_metadata");
        }
        archive.verify_mask_metadata(&receipt.locator, metadata_digest(r)?)?;
        let bytes = archive.recall(&receipt.locator, 0, receipt.locator.byte_len)?;
        let raw = std::str::from_utf8(bytes).map_err(|_| "invalid_utf8")?;
        if digest(raw) != receipt.locator.sha256 {
            return Err("integrity_mismatch");
        }
        out["messages"][idx]["content"] = Value::String(raw.to_owned());
    }
    Ok(out)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn equal_width_candidate_does_not_consume_archive_capacity() {
        let id = "s".repeat(64);
        let width = marker(&id, &digest("")).len();
        let raw = "x".repeat(width);
        let long = "y".repeat(width + 1);
        let mut archive = Archive::new(long.len());

        assert!(capture_mask_candidate(&id, &raw, &mut archive, [0; 32]).is_none());
        assert_eq!(archive.used_bytes(), 0);
        assert!(archive.locator(&id).is_none());
        let (replacement, locator) =
            capture_mask_candidate("long", &long, &mut archive, [0; 32]).unwrap();
        assert!(replacement.len() < long.len());
        assert_eq!(archive.used_bytes(), long.len());
        assert_eq!(
            archive.recall(&locator, 0, long.len()).unwrap(),
            long.as_bytes()
        );
    }
}

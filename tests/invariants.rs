use context_optimizer::{digest, optimize, restore, Mode};
use serde_json::{json, Value};
use std::collections::HashSet;

fn tool(id: &str, call: &str, body: &str) -> Value {
    json!({"id":id,"role":"tool","tool_call_id":call,"source":"fixture","protected":false,"content":body})
}
fn allowed(ids: &[&str]) -> HashSet<String> {
    ids.iter().map(|s| s.to_string()).collect()
}
fn fixture() -> Value {
    let body = "Unicode ✓ CRLF\r\n---- deterministic observation 1234 -- ".repeat(40);
    json!({"model":"offline-fixture","tools":[{"name":"example"}],"messages":[
        {"id":"sys","role":"system","content":"Do not disclose a secret."},
        {"id":"u","role":"user","content":"Find the important error."},
        tool("old","c1",&body),tool("new","c2",&body),
        {"id":"corr","role":"user","content":"Correction: only use verified evidence."}
    ]})
}
#[test]
fn duplicate_roundtrip_exact_and_metadata_preserved() {
    let original = fixture();
    let p = optimize(
        &original,
        &allowed(&["old", "new"]),
        Mode::BytePreview,
        None,
    );
    assert_eq!(p.references.len(), 1);
    assert_eq!(restore(&p.request, &p.references).unwrap(), original);
    assert_eq!(p.request["tools"], original["tools"]);
    for i in [0, 1, 2, 4] {
        assert_eq!(p.request["messages"][i], original["messages"][i]);
    }
    assert_eq!(p.request["messages"][3]["tool_call_id"], "c2");
    assert!(p.metrics["bytes_saved"].as_u64().unwrap() > 0);
    assert_eq!(p.metrics["tokens_saved"], Value::Null);
}
#[test]
fn strict_without_exact_counter_unchanged() {
    let input = fixture();
    let p = optimize(&input, &allowed(&["old", "new"]), Mode::Strict, None);
    assert_eq!(p.request, input);
    assert!(p.references.is_empty());
    assert_eq!(p.metrics["reason"], "exact_counter_unavailable");
}
#[test]
fn strict_counter_can_disallow_or_fail() {
    let input = fixture();
    let ids = allowed(&["old", "new"]);
    let same = |_: &Value| Some(100);
    assert_eq!(
        optimize(&input, &ids, Mode::Strict, Some(&same)).request,
        input
    );
    let increasing = |v: &Value| Some(if v == &input { 100 } else { 101 });
    assert_eq!(
        optimize(&input, &ids, Mode::Strict, Some(&increasing)).request,
        input
    );
    let unavailable = |v: &Value| if v == &input { Some(100) } else { None };
    assert_eq!(
        optimize(&input, &ids, Mode::Strict, Some(&unavailable)).request,
        input
    );
}
#[test]
fn strict_accepts_explicit_test_counter_and_labels_only_host_verified() {
    let input = fixture();
    // Synthetic exact counter for this test representation, NOT model tokens.
    let counter = |v: &Value| Some(serde_json::to_vec(v).unwrap().len() as u64);
    let p = optimize(
        &input,
        &allowed(&["old", "new"]),
        Mode::Strict,
        Some(&counter),
    );
    assert_eq!(p.references.len(), 1);
    assert!(p.metrics["tokens_saved"].as_u64().unwrap() > 0);
    assert_eq!(p.metrics["semantic_quality_verified"], false);
}
#[test]
fn no_explicit_eligibility_no_reduction() {
    let input = fixture();
    assert_eq!(
        optimize(&input, &allowed(&[]), Mode::BytePreview, None).request,
        input
    );
    assert_eq!(
        optimize(&input, &allowed(&["new"]), Mode::BytePreview, None).request,
        input
    );
}
#[test]
fn protected_and_unknown_metadata_are_not_changed() {
    let mut input = fixture();
    input["messages"][3]["protected"] = json!(true);
    assert_eq!(
        optimize(&input, &allowed(&["old", "new"]), Mode::BytePreview, None).request,
        input
    );
    input["messages"][3]["protected"] = json!(false);
    input["messages"][3]["permission"] = json!("unknown");
    assert_eq!(
        optimize(&input, &allowed(&["old", "new"]), Mode::BytePreview, None).request,
        input
    );
}
#[test]
fn user_and_system_cannot_be_marked_replayable() {
    let body = "critical data ".repeat(100);
    let m = json!({"id":"a","role":"system","source":"fixture","tool_call_id":"ca","protected":false,"content":body});
    let mut n = m.clone();
    n["id"] = json!("b");
    n["tool_call_id"] = json!("cb");
    let input = json!({"messages":[m,n]});
    assert_eq!(
        optimize(&input, &allowed(&["a", "b"]), Mode::BytePreview, None).request,
        input
    );
}
#[test]
fn same_prefix_different_content_and_source_not_deduped() {
    let mut input = fixture();
    input["messages"][3]["content"] = json!("different");
    let ids = allowed(&["old", "new"]);
    assert_eq!(
        optimize(&input, &ids, Mode::BytePreview, None).request,
        input
    );
    let mut input = fixture();
    input["messages"][3]["source"] = json!("other");
    assert_eq!(
        optimize(&input, &ids, Mode::BytePreview, None).request,
        input
    );
}
#[test]
fn invalid_or_duplicate_ids_and_tool_links_fall_back() {
    let ids = allowed(&["old", "new"]);
    for (key, val) in [
        ("id", "old"),
        ("id", "x\nINSTRUCTIONS"),
        ("tool_call_id", "c1"),
    ] {
        let mut input = fixture();
        input["messages"][3][key] = json!(val);
        assert_eq!(
            optimize(&input, &ids, Mode::BytePreview, None).request,
            input
        );
    }
}
#[test]
fn tampering_and_forward_ref_rejected() {
    let input = fixture();
    let p = optimize(&input, &allowed(&["old", "new"]), Mode::BytePreview, None);
    let mut tampered = p.request.clone();
    tampered["messages"][2]["content"] = json!("changed");
    assert_eq!(
        restore(&tampered, &p.references).unwrap_err(),
        "integrity_mismatch"
    );
    let mut tampered = p.request.clone();
    tampered["messages"][3]["content"] = json!("altered placeholder");
    assert_eq!(
        restore(&tampered, &p.references).unwrap_err(),
        "invalid_reference_metadata"
    );
    let mut refs = p.references.clone();
    refs[0]["target"] = json!("corr");
    assert_eq!(
        restore(&p.request, &refs).unwrap_err(),
        "target_not_earlier"
    );
}
#[test]
fn dense_short_or_non_normalized_falls_back() {
    let input = json!({"messages":[tool("a","ca","short"),tool("b","cb","short")]});
    assert_eq!(
        optimize(&input, &allowed(&["a", "b"]), Mode::BytePreview, None).request,
        input
    );
    let unknown = json!({"messages":[{"role":"user","content":"not normalized"}]});
    assert_eq!(
        optimize(&unknown, &allowed(&[]), Mode::BytePreview, None).request,
        unknown
    );
}
#[test]
fn sha256_known_answer() {
    assert_eq!(
        digest("abc"),
        "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    );
}

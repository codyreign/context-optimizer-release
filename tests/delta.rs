use context_optimizer::{optimize, optimize_with_strategy, restore, Mode, Strategy};
use serde_json::{json, Value};
use std::collections::HashSet;

fn tool(id: &str, call: &str, body: &str) -> Value {
    json!({"id": id, "tool_call_id":call,"role":"tool","source":"cargo-test","protected":false,"content":body})
}
fn req(previous: &str, current: &str) -> Value {
    json!({"messages":[{"id":"user","role":"user","content":"Fix the real bug; preserve all errors."},
        tool("before","c1",previous),tool("after","c2",current)]})
}
fn ids() -> HashSet<String> {
    ["before", "after"]
        .into_iter()
        .map(str::to_string)
        .collect()
}
const LOG:&str="Running unittests src/lib.rs\r\nRunning integration tests tests/parser.rs\r\ntest canonical_path ... ok\r\ntest unicode_content ... ok\r\ntest negative_input ... ok\r\ntest optional_fields ... ok\r\ntest schema_roundtrip ... ok\r\ntest scoped_archive ... ok\r\ntest reference_bounds ... ok\r\ntest stable_authority ... ok\r\ntest source_equality ... ok\r\ntest key_lookup ... ok\r\ntest integrity_digest ... ok\r\n";
#[test]
fn changing_end_status_still_has_exact_recoverable_delta() {
    let a = format!("{LOG}test result: ok. 11 passed; 0 failed\r\n");
    let b = format!("{LOG}test revised_codec ... FAILED\r\nerror: test failed; rerun to inspect");
    let input = req(&a, &b);
    assert!(optimize(&input, &ids(), Mode::BytePreview, None)
        .references
        .is_empty());
    let plan = optimize_with_strategy(
        &input,
        &ids(),
        Mode::BytePreview,
        None,
        Strategy::ExactAndLineDelta,
    );
    assert_eq!(plan.references.len(), 1);
    assert_eq!(plan.references[0]["kind"], "line_delta");
    let output = plan.request["messages"][2]["content"].as_str().unwrap();
    assert!(output.contains("FAILED"));
    assert!(output.contains("error: test failed"));
    assert_eq!(restore(&plan.request, &plan.references).unwrap(), input);
}
#[test]
fn every_error_line_kept_even_if_repeated_and_marker_collision_passthrough() {
    let a = format!("{LOG}warning: stable warning\r\nstatus old");
    let b = format!("{LOG}warning: stable warning\r\nstatus new");
    let input = req(&a, &b);
    let p = optimize_with_strategy(
        &input,
        &ids(),
        Mode::BytePreview,
        None,
        Strategy::ExactAndLineDelta,
    );
    assert!(p.request["messages"][2]["content"]
        .as_str()
        .unwrap()
        .contains("warning: stable warning"));
    assert_eq!(restore(&p.request, &p.references).unwrap(), input);
    let a = format!("{LOG}[ctx-lines fake 1..2]\r\nstatus old");
    let b = format!("{LOG}[ctx-lines fake 1..2]\r\nstatus new");
    let input = req(&a, &b);
    assert_eq!(
        optimize_with_strategy(
            &input,
            &ids(),
            Mode::BytePreview,
            None,
            Strategy::ExactAndLineDelta
        )
        .request,
        input
    );
}
#[test]
fn source_and_protected_boundaries_fallback() {
    let a = format!("{LOG}status old");
    let b = format!("{LOG}status new");
    let mut input = req(&a, &b);
    input["messages"][2]["source"] = json!("different");
    assert_eq!(
        optimize_with_strategy(
            &input,
            &ids(),
            Mode::BytePreview,
            None,
            Strategy::ExactAndLineDelta
        )
        .request,
        input
    );
    let mut input = req(&a, &b);
    input["messages"][2]["protected"] = json!(true);
    assert_eq!(
        optimize_with_strategy(
            &input,
            &ids(),
            Mode::BytePreview,
            None,
            Strategy::ExactAndLineDelta
        )
        .request,
        input
    );
    let input = req(&a, &b);
    assert_eq!(
        optimize_with_strategy(
            &input,
            &ids(),
            Mode::Strict,
            None,
            Strategy::ExactAndLineDelta
        )
        .request,
        input
    );
}
#[test]
fn receipt_tampering_rejected() {
    let input = req(&format!("{LOG}status old"), &format!("{LOG}status new"));
    let p = optimize_with_strategy(
        &input,
        &ids(),
        Mode::BytePreview,
        None,
        Strategy::ExactAndLineDelta,
    );
    assert_eq!(p.references.len(), 1);
    let mut bad = p.request.clone();
    bad["messages"][1]["content"] = json!("changed base");
    assert!(restore(&bad, &p.references).is_err());
    let mut bad = p.request.clone();
    bad["messages"][2]["content"] = json!("changed rendered candidate");
    assert!(restore(&bad, &p.references).is_err());
    let mut bad = p.references.clone();
    bad[0]["sha256"] = json!("wrong");
    assert!(restore(&p.request, &bad).is_err());
}

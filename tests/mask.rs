use context_optimizer::{
    archive::Archive,
    mask::{preview_mask, recover},
};
use serde_json::{json, Value};
use std::collections::HashSet;
fn data() -> Value {
    let long =
        "Completed routine scan: item read normally, archived output can be reopened. ".repeat(15);
    json!({"messages":[{"id":"u","role":"user","content":"Read only"},
 {"id":"old","role":"tool","tool_call_id":"c1","source":"scan","protected":false,"content":long},
 {"id":"critical","role":"tool","tool_call_id":"c2","source":"scan","protected":false,"content":"error: permission denied"},
 {"id":"new1","role":"tool","tool_call_id":"c3","source":"scan","protected":false,"content":"fresh"},
 {"id":"new2","role":"tool","tool_call_id":"c4","source":"scan","protected":false,"content":"fresh"}]})
}
fn ids() -> HashSet<String> {
    ["old", "critical", "new1", "new2", "u"]
        .into_iter()
        .map(str::to_owned)
        .collect()
}
#[test]
fn exact_archive_and_retrieval_and_recent_pinned() {
    let input = data();
    let mut a = Archive::new(100_000);
    let p = preview_mask(&input, &ids(), &ids(), &mut a, 0);
    assert_eq!(p.receipts.len(), 1);
    assert_eq!(recover(&p, &a).unwrap(), input);
    assert_eq!(p.request["messages"][0], input["messages"][0]);
    for i in 2..5 {
        assert_eq!(p.request["messages"][i], input["messages"][i]);
    }
    assert!(recover(&p, &Archive::new(100_000)).is_err());
}
#[test]
fn no_approval_or_capacity_no_mask() {
    let input = data();
    let mut a = Archive::new(1);
    assert_eq!(
        preview_mask(&input, &ids(), &ids(), &mut a, 2).request,
        input
    );
    let mut a = Archive::new(100_000);
    assert_eq!(
        preview_mask(&input, &ids(), &HashSet::new(), &mut a, 2).request,
        input
    );
}

#[test]
fn short_stale_record_does_not_use_capacity_needed_by_long_record() {
    let mut input = data();
    let short_id = "s".repeat(64);
    let long_len = input["messages"][1]["content"].as_str().unwrap().len();
    let short = json!({"id":short_id,"role":"tool","tool_call_id":"short-call","source":"scan","protected":false,"content":"s".repeat(246)});
    input["messages"]
        .as_array_mut()
        .unwrap()
        .insert(1, short.clone());
    let mut allowed = ids();
    allowed.insert(short_id.clone());
    let mut archive = Archive::new(long_len);
    let plan = preview_mask(&input, &allowed, &allowed, &mut archive, 2);
    assert_eq!(plan.request["messages"][1], short);
    assert!(archive.locator(&short_id).is_none());
    assert_eq!(archive.used_bytes(), long_len);
    assert_eq!(plan.receipts.len(), 1);
    assert_eq!(plan.receipts[0].id, "old");
    assert_eq!(recover(&plan, &archive).unwrap(), input);
}

#[test]
fn malformed_and_duplicate_ids_fail_closed_without_archive_changes() {
    for bad_id in ["old", "", "not valid"] {
        let mut input = data();
        input["messages"][4]["id"] = json!(bad_id);
        let mut archive = Archive::new(100_000);
        let plan = preview_mask(&input, &ids(), &ids(), &mut archive, 2);
        assert_eq!(plan.request, input);
        assert!(plan.receipts.is_empty());
        assert_eq!(archive.used_bytes(), 0);
    }
}

#[test]
fn only_exact_test_success_summaries_can_be_masked() {
    let summary = "test result: ok. 3 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.00s";
    let log = format!("    Finished test profile\r\n    Running tests\\archive.rs\r\n\r\nrunning 3 tests\r\n{}\r\n{}\r\n", "test archive_roundtrip ... ok\r\n".repeat(12), summary);
    let mut input = data();
    input["messages"][1]["source"] = json!("test");
    input["messages"][1]["content"] = json!(log);
    let mut archive = Archive::new(log.len());
    let plan = preview_mask(&input, &ids(), &ids(), &mut archive, 2);
    assert_eq!(plan.receipts.len(), 1);
    assert_eq!(archive.used_bytes(), log.len());
    assert_eq!(recover(&plan, &archive).unwrap(), input);

    let cases = [
        ("scan", log.clone()),
        ("test", log.replace("0 failed", "1 failed")),
        (
            "test",
            log.replace("test result: ok.", "test result: FAILED."),
        ),
        ("test", log.replace("3 passed", "some passed")),
        ("test", log.replace("0.00s", "unknown")),
        ("test", log.replace(summary, "test result: unknown")),
        (
            "test",
            log.replace(summary, &format!("{summary} unexpected text")),
        ),
        ("test", format!("{log}error[E0123]: compile error\r\n")),
        ("test", format!("{log}warning: unexpected behavior\r\n")),
        ("test", format!("{log}thread panicked\r\n")),
        ("test", format!("{log}some steps failed\r\n")),
    ];
    for (source, content) in cases {
        input["messages"][1]["source"] = json!(source);
        input["messages"][1]["content"] = json!(content);
        let mut archive = Archive::new(100_000);
        let plan = preview_mask(&input, &ids(), &ids(), &mut archive, 2);
        assert_eq!(plan.request, input);
        assert!(plan.receipts.is_empty());
        assert_eq!(archive.used_bytes(), 0);
    }
}

#[test]
fn test_success_does_not_bypass_protected_or_recent_guards() {
    let log = format!("{}test result: ok. 9 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.00s", "test example ... ok\n".repeat(17));
    let mut input = data();
    for index in [1, 3, 4] {
        input["messages"][index]["source"] = json!("test");
        input["messages"][index]["content"] = json!(log);
    }
    input["messages"][1]["protected"] = json!(true);
    let mut archive = Archive::new(100_000);
    let plan = preview_mask(&input, &ids(), &ids(), &mut archive, 2);
    assert_eq!(plan.request, input);
    assert!(plan.receipts.is_empty());
    assert_eq!(archive.used_bytes(), 0);
}

#[test]
fn invalid_tool_linkage_fails_closed_before_archive_capture() {
    for bad_link in [
        json!("c1"),
        json!(""),
        json!("invalid link"),
        json!(7),
        Value::Null,
    ] {
        let mut input = data();
        input["messages"][4]["tool_call_id"] = bad_link;
        let mut archive = Archive::new(100_000);
        let plan = preview_mask(&input, &ids(), &ids(), &mut archive, 0);
        assert_eq!(plan.request, input);
        assert!(plan.receipts.is_empty());
        assert_eq!(archive.used_bytes(), 0);
    }
    let mut input = data();
    input["messages"][4]
        .as_object_mut()
        .unwrap()
        .remove("tool_call_id");
    let mut archive = Archive::new(100_000);
    let plan = preview_mask(&input, &ids(), &ids(), &mut archive, 0);
    assert_eq!(plan.request, input);
    assert!(plan.receipts.is_empty());
    assert_eq!(archive.used_bytes(), 0);
}

#[test]
fn changed_mask_metadata_is_rejected() {
    let input = data();
    let mut archive = Archive::new(100_000);
    for (field, value) in [
        ("source", json!("different-source")),
        ("tool_call_id", json!("different-call")),
        ("extra", json!(true)),
        ("role", json!("assistant")),
        ("protected", json!(true)),
    ] {
        let mut plan = preview_mask(&input, &ids(), &ids(), &mut archive, 0);
        assert_eq!(plan.receipts.len(), 1);
        assert_eq!(recover(&plan, &archive).unwrap(), input);
        plan.request["messages"][1][field] = value;
        assert!(recover(&plan, &archive).is_err(), "changed {field}");
    }
    let mut plan = preview_mask(&input, &ids(), &ids(), &mut archive, 0);
    plan.request["messages"][1]
        .as_object_mut()
        .unwrap()
        .remove("source");
    assert!(recover(&plan, &archive).is_err());
}

#[test]
fn archive_binding_cannot_be_replaced_and_recovery_rejects_ambiguous_ids() {
    let input = data();
    let mut archive = Archive::new(100_000);
    let mut plan = preview_mask(&input, &ids(), &ids(), &mut archive, 0);
    let mut changed = input.clone();
    changed["messages"][1]["source"] = json!("other");
    let rejected = preview_mask(&changed, &ids(), &ids(), &mut archive, 0);
    assert_eq!(rejected.request, changed);
    assert!(rejected.receipts.is_empty());
    assert_eq!(recover(&plan, &archive).unwrap(), input);
    plan.request["messages"][4]["id"] = json!("old");
    assert!(recover(&plan, &archive).is_err());
    plan.request["messages"][4]["id"] = json!("new2");
    plan.request["messages"][4]["tool_call_id"] = json!("c1");
    assert!(recover(&plan, &archive).is_err());
}

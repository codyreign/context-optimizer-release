use context_optimizer::{optimize_with_strategy, restore, Mode, Strategy};
use serde_json::{json, Value};
use std::collections::HashSet;

fn next(s: &mut u64) -> u64 {
    *s ^= *s << 13;
    *s ^= *s >> 7;
    *s ^= *s << 17;
    *s
}
fn tool(i: usize, body: String, protected: bool) -> Value {
    json!({"id":format!("r{i}"),"tool_call_id":format!("c{i}"),"role":"tool","source":"test-fixture","protected":protected,"content":body})
}
#[test]
fn randomized_exact_recovery_and_fallback_invariants() {
    let mut seed = 0x91e723aa7b754d19u64;
    let mut emitted = 0usize;
    for i in 0..1500 {
        let n = 15 + (next(&mut seed) % 30) as usize;
        let old = (0..n)
            .map(|j| {
                format!(
                    "observation {i} line {j}: value {:016x} UTF-8 水\r\n",
                    next(&mut seed)
                )
            })
            .collect::<Vec<_>>();
        let mut new = old.clone();
        let pivot = (next(&mut seed) % n as u64) as usize;
        new[pivot] = format!("error: changed record {i} {}\r\n", next(&mut seed));
        if i % 5 == 0 {
            new = old.clone();
        }
        if i % 7 == 0 {
            new.push("[ctx-lines untrusted marker]\n".to_owned());
        }
        let mut req = json!({"model":"fixture","tools":[{"name":"never_change","schema":{"type":"object"}}],"messages":[
         {"id":"u","role":"user","content":"Never omit an exact constraint."},
         tool(0,old.concat(),false),tool(1,new.concat(),false),
         tool(2,"protected evidence".repeat(45),true),
         {"id":"correction","role":"user","content":"Keep this correction verbatim."}
        ]});
        if i % 11 == 0 {
            req["messages"][2]["source"] = json!("different");
        }
        if i % 13 == 0 {
            req["messages"][2]["metadata"] = json!({"scope":"unverified"});
        }
        let allow: HashSet<String> = ["r0", "r1", "r2", "correction"]
            .into_iter()
            .map(str::to_owned)
            .collect();
        let fallback = optimize_with_strategy(
            &req,
            &allow,
            Mode::Strict,
            None,
            Strategy::ExactAndLineDelta,
        );
        assert_eq!(fallback.request, req);
        assert!(fallback.references.is_empty());
        let counter = |v: &Value| Some(serde_json::to_vec(v).unwrap().len() as u64);
        let plan = optimize_with_strategy(
            &req,
            &allow,
            Mode::Strict,
            Some(&counter),
            Strategy::ExactAndLineDelta,
        );
        assert_eq!(restore(&plan.request, &plan.references).unwrap(), req);
        assert_eq!(plan.request["tools"], req["tools"]);
        for j in [0, 3, 4] {
            assert_eq!(plan.request["messages"][j], req["messages"][j]);
        }
        if !plan.references.is_empty() {
            emitted += 1;
            assert!(counter(&plan.request) < counter(&req));
            let mut corrupted = plan.references.clone();
            corrupted[0]["sha256"] = json!("corrupted");
            assert!(restore(&plan.request, &corrupted).is_err());
        } else {
            assert_eq!(plan.request, req);
        }
        let constant = |_: &Value| Some(1);
        assert_eq!(
            optimize_with_strategy(
                &req,
                &allow,
                Mode::Strict,
                Some(&constant),
                Strategy::ExactAndLineDelta
            )
            .request,
            req
        );
        if i % 17 == 0 {
            let mut malformed = req.clone();
            malformed["messages"][2]["tool_call_id"] = json!("c0");
            let m = optimize_with_strategy(
                &malformed,
                &allow,
                Mode::BytePreview,
                None,
                Strategy::ExactAndLineDelta,
            );
            assert_eq!(m.request, malformed);
            assert!(m.references.is_empty());
        }
    }
    assert!(emitted > 200);
}

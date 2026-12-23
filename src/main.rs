use context_optimizer::{discovery::Catalog, optimize_with_strategy, restore, Mode, Strategy};
use serde_json::{json, Value};
use std::{
    collections::HashSet,
    io::{self, Read},
};

const MAX_INPUT_BYTES: u64 = 16 * 1024 * 1024;

fn run() -> Result<(), String> {
    let command = std::env::args().nth(1).unwrap_or_else(|| "plan".into());
    if !matches!(
        command.as_str(),
        "plan"
            | "preview"
            | "preview-delta"
            | "restore"
            | "discover"
            | "discover-ranked"
            | "get-tool"
    ) {
        return Err(
            "Usage: context-optimizer [plan|preview|preview-delta|restore|discover|discover-ranked|get-tool] < JSON".into(),
        );
    }
    let mut raw = Vec::new();
    io::stdin()
        .take(MAX_INPUT_BYTES + 1)
        .read_to_end(&mut raw)
        .map_err(|_| "stdin read failed")?;
    if raw.len() as u64 > MAX_INPUT_BYTES {
        return Err("input limit exceeded".into());
    }
    let input: Value = serde_json::from_slice(&raw).map_err(|_| "invalid JSON")?;
    if matches!(
        command.as_str(),
        "discover" | "discover-ranked" | "get-tool"
    ) {
        let tools = input
            .get("tools")
            .and_then(Value::as_array)
            .ok_or("missing authorized tools")?;
        let catalog = Catalog::new(tools.clone()).map_err(str::to_owned)?;
        if matches!(command.as_str(), "discover" | "discover-ranked") {
            let query = input.get("query").and_then(Value::as_str).unwrap_or("");
            let offset = input
                .get("offset")
                .and_then(Value::as_u64)
                .and_then(|v| usize::try_from(v).ok())
                .unwrap_or(0);
            let limit = input
                .get("limit")
                .and_then(Value::as_u64)
                .and_then(|v| usize::try_from(v).ok())
                .unwrap_or(10);
            let result = if command == "discover-ranked" {
                catalog.search_ranked(query, offset, limit)
            } else {
                catalog.search(query, offset, limit)
            };
            println!("{result}");
        } else {
            let name = input
                .get("name")
                .and_then(Value::as_str)
                .ok_or("missing name")?;
            let tool = catalog.get(name).ok_or("unknown authorized tool")?;
            println!("{}", json!({"tool":tool}));
        }
        return Ok(());
    }
    let request = input.get("request").ok_or("missing request")?;
    if command == "restore" {
        let refs = input
            .get("references")
            .and_then(Value::as_array)
            .ok_or("missing references")?;
        let restored = restore(request, refs).map_err(str::to_owned)?;
        println!("{}", json!({"request":restored}));
    } else {
        let allowed: HashSet<String> = input
            .get("replayable_ids")
            .and_then(Value::as_array)
            .map(|ids| {
                ids.iter()
                    .filter_map(Value::as_str)
                    .map(str::to_owned)
                    .collect()
            })
            .unwrap_or_default();
        let mode = if command == "preview" || command == "preview-delta" {
            Mode::BytePreview
        } else {
            Mode::Strict
        };
        let strategy = if command == "preview-delta" {
            Strategy::ExactAndLineDelta
        } else {
            Strategy::ExactOnly
        };
        let plan = optimize_with_strategy(request, &allowed, mode, None, strategy);
        println!(
            "{}",
            json!({"request":plan.request,"references":plan.references,"metrics":plan.metrics})
        );
    }
    Ok(())
}

fn main() {
    if let Err(error) = run() {
        eprintln!("{}", json!({"error":error}));
        std::process::exit(2);
    }
}

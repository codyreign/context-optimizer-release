use context_optimizer::discovery::Catalog;
use serde_json::json;
#[test]
fn discovery_retrieves_exact_schema_and_avoids_preloading() {
    let a = json!({"name":"gmail_search","description":"Find email messages","inputSchema":{"type":"object","properties":{"q":{"type":"string"}}},"annotations":{"readOnlyHint":true}});
    let b = json!({"name":"git_status","description":"Check repository status","inputSchema":{"type":"object","properties":{"path":{"type":"string"}}}});
    let c = Catalog::new(vec![a.clone(), b.clone()]).unwrap();
    let hits = c.search("email", 0, 10);
    assert_eq!(hits["total_matches"], 1);
    assert_eq!(hits["results"][0]["name"], "gmail_search");
    assert!(hits["results"][0].get("inputSchema").is_none());
    assert_eq!(c.get("gmail_search"), Some(&a));
    assert_eq!(c.get("not_authorized"), None);
}
#[test]
fn pagination_and_exact_lookup_make_all_tools_reachable() {
    let tools=(0..102).map(|i|json!({"name":format!("tool_{i:03}"),"description":"test","inputSchema":{"type":"object"}})).collect();
    let c = Catalog::new(tools).unwrap();
    let first = c.search("", 0, 50);
    let second = c.search("", 50, 50);
    let third = c.search("", 100, 50);
    assert_eq!(first["next_offset"], 50);
    assert_eq!(second["next_offset"], 100);
    assert!(third["next_offset"].is_null());
    assert_eq!(third["results"].as_array().unwrap().len(), 2);
    assert_eq!(
        c.search("tool_101", 0, 10)["results"][0]["name"],
        "tool_101"
    );
}
#[test]
fn unknown_query_and_ambiguous_catalog_are_safe() {
    let tool = json!({"name":"a","inputSchema":{"type":"object"}});
    assert!(Catalog::new(vec![tool.clone(), tool.clone()]).is_err());
    let c = Catalog::new(vec![tool]).unwrap();
    assert_eq!(c.search("nonexistent", 0, 5)["total_matches"], 0);
    assert_eq!(c.search("", 0, 5)["total_matches"], 1);
    assert!(Catalog::new(vec![json!({"name":"bad\nrole","inputSchema":{}})]).is_err());
}
#[test]
fn ranked_search_prioritizes_retrieval_name_and_preserves_schema_recall() {
    let target = json!({"name":"drive_search_files","description":"Search document files by title or content.","inputSchema":{"type":"object","properties":{"q":{"type":"string"}}}});
    let noisy = json!({"name":"drive_update_file","description":"Search existing document files by title before updating a file. Search all documents and find file names.","inputSchema":{"type":"object"}});
    let unrelated = json!({"name":"calendar_create_event","description":"Create a new event, then search calendar.","inputSchema":{"type":"object"}});
    let c = Catalog::new(vec![target.clone(), noisy, unrelated]).unwrap();
    let ranked = c.search_ranked("find files in Drive", 0, 1);
    assert_eq!(ranked["results"][0]["name"], "drive_search_files");
    assert!(ranked["results"][0].get("inputSchema").is_none());
    assert_eq!(c.get("drive_search_files"), Some(&target));
    let mut all = Vec::new();
    let mut offset = 0;
    loop {
        let page = c.search_ranked("", offset, 1);
        all.push(page["results"][0]["name"].as_str().unwrap().to_owned());
        match page["next_offset"].as_u64() {
            Some(n) => offset = n as usize,
            None => break,
        }
    }
    assert_eq!(
        all,
        vec![
            "calendar_create_event",
            "drive_search_files",
            "drive_update_file"
        ]
    );
    assert_eq!(
        c.search_ranked("drive_update_file", 0, 1)["results"][0]["name"],
        "drive_update_file"
    );
    assert!(c.get("nonexistent").is_none());
}
#[test]
fn ranked_search_preserves_all_original_candidates_and_new_catalog_tools() {
    let read = json!({"name":"repo_get_file","description":"Read exact source contents","inputSchema":{"type":"object"}});
    let mutate = json!({"name":"repo_write_file","description":"Read current source before changing it","inputSchema":{"type":"object"}});
    let extra = json!({"name":"new_file_search","description":"Find files in a newly authorized repository","inputSchema":{"type":"object","required":["path"]}});
    let old = Catalog::new(vec![read.clone(), mutate.clone()]).unwrap();
    let c = Catalog::new(vec![read, mutate, extra.clone()]).unwrap();
    let q = "find source file";
    let base = c.search(q, 0, 50);
    let ranked = c.search_ranked(q, 0, 50);
    let names = |v: &serde_json::Value| {
        v["results"]
            .as_array()
            .unwrap()
            .iter()
            .map(|r| r["name"].as_str().unwrap().to_owned())
            .collect::<std::collections::HashSet<_>>()
    };
    assert!(names(&base).is_subset(&names(&ranked)));
    assert!(old.get("new_file_search").is_none());
    assert_eq!(c.get("new_file_search"), Some(&extra));
    assert_eq!(
        c.search_ranked("new_file_search", 0, 1)["results"][0]["name"],
        "new_file_search"
    );
    assert_eq!(c.search_ranked("unmatched_xyz", 0, 1)["total_matches"], 0);
}

//! Local, host-authorized progressive tool discovery. Does not invoke tools.
use serde_json::{json, Value};
use std::collections::{HashMap, HashSet};

const MAX_TOOLS: usize = 10_000;
const MAX_PAGE: usize = 50;
const MAX_SUMMARY: usize = 160;

#[derive(Clone)]
pub struct Catalog {
    tools: Vec<Value>,
}

fn tool_name(t: &Value) -> Option<&str> {
    t.get("name")?.as_str().filter(|s| {
        !s.is_empty()
            && s.len() <= 128
            && s.bytes()
                .all(|c| c.is_ascii_alphanumeric() || matches!(c, b'-' | b'_' | b'.' | b':'))
    })
}
fn words(s: &str) -> Vec<String> {
    s.split(|c: char| !c.is_alphanumeric())
        .filter(|w| !w.is_empty())
        .map(str::to_lowercase)
        .collect()
}

fn normalized(word: &str) -> String {
    if word.len() > 4 && word.ends_with("ies") {
        format!("{}y", &word[..word.len() - 3])
    } else if word.len() > 3
        && word.ends_with('s')
        && !["ss", "us", "is"]
            .iter()
            .any(|suffix| word.ends_with(suffix))
    {
        word[..word.len() - 1].to_owned()
    } else {
        word.to_owned()
    }
}

fn normalized_words(s: &str) -> HashSet<String> {
    words(s).iter().map(|w| normalized(w)).collect()
}

// Generic retrieval verbs, not provider names, permissions, or instructions.
fn aliases(word: &str) -> &[&str] {
    match word {
        "find" => &["search", "lookup"],
        "lookup" => &["search", "get", "read"],
        "retrieve" => &["get", "read", "fetch"],
        "fetch" => &["get", "read"],
        "read" => &["get", "fetch"],
        "show" => &["list", "get", "search"],
        "book" => &["create", "reserve"],
        _ => &[],
    }
}

fn action_term(word: &str) -> bool {
    matches!(
        word,
        "search"
            | "find"
            | "lookup"
            | "retrieve"
            | "fetch"
            | "read"
            | "get"
            | "list"
            | "show"
            | "book"
            | "create"
            | "check"
    )
}

fn stop_word(word: &str) -> bool {
    matches!(
        word,
        "a" | "an"
            | "the"
            | "to"
            | "in"
            | "of"
            | "from"
            | "by"
            | "and"
            | "for"
            | "with"
            | "as"
            | "on"
            | "is"
            | "be"
            | "my"
            | "me"
            | "this"
            | "that"
            | "its"
            | "about"
            | "up"
            | "new"
    )
}

impl Catalog {
    /// `tools` must be the subset already authorized by the host. No authority is granted.
    pub fn new(tools: Vec<Value>) -> Result<Self, &'static str> {
        if tools.len() > MAX_TOOLS {
            return Err("catalog_limit");
        }
        let mut seen = HashSet::new();
        for t in &tools {
            let name = tool_name(t).ok_or("invalid_name")?;
            if !seen.insert(name) {
                return Err("duplicate_name");
            }
            if !t.get("inputSchema").is_some_and(Value::is_object) {
                return Err("missing_schema");
            }
        }
        Ok(Self { tools })
    }

    /// Search includes description and name, never dumps schemas, does not execute.
    /// Empty query paginates every tool. Nonempty search includes any matching term.
    /// The host should allow a widened/empty query or exact lookup when uncertain.
    pub fn search(&self, query: &str, offset: usize, limit: usize) -> Value {
        if query.len() > 1024 {
            return json!({"error":"query_limit"});
        }
        let q = words(query);
        let mut matches = Vec::new();
        for t in &self.tools {
            let name = tool_name(t).unwrap();
            let desc = t.get("description").and_then(Value::as_str).unwrap_or("");
            let terms = words(&format!("{name} {desc}"));
            let score = q
                .iter()
                .filter(|word| terms.iter().any(|term| term == *word))
                .count();
            let exact = usize::from(!query.is_empty() && name.eq_ignore_ascii_case(query));
            if q.is_empty() || score > 0 || exact > 0 {
                matches.push((exact, score, name, desc));
            }
        }
        matches.sort_unstable_by(|a, b| b.0.cmp(&a.0).then(b.1.cmp(&a.1)).then(a.2.cmp(b.2)));
        let total = matches.len();
        let limit = limit.clamp(1, MAX_PAGE);
        let results: Vec<_> = matches
            .iter()
            .skip(offset)
            .take(limit)
            .map(|(_, _, name, desc)| {
                let summary: String = desc.chars().take(MAX_SUMMARY).collect();
                json!({"name":name,"description_preview":summary})
            })
            .collect();
        let next = offset
            .checked_add(results.len())
            .filter(|n| *n < total && !results.is_empty());
        json!({"results":results,"total_matches":total,"authorized_catalog_size":self.tools.len(),
               "next_offset":next,"can_list_all":true})
    }

    /// Experimental name-weighted, IDF lexical ranking with general action aliases.
    /// This is discovery only, not semantic or authorization classification.
    /// Retain all old lexical matches and exact retrieval; empty-query enumeration unchanged.
    pub fn search_ranked(&self, query: &str, offset: usize, limit: usize) -> Value {
        if query.len() > 1024 {
            return json!({"error":"query_limit"});
        }
        let raw_query = words(query);
        let q: Vec<_> = raw_query
            .iter()
            .map(|w| normalized(w))
            .filter(|w| !stop_word(w))
            .collect();
        if q.is_empty() {
            return self.search(query, offset, limit);
        }
        let mut freq: HashMap<String, usize> = HashMap::new();
        let indexed: Vec<_> = self
            .tools
            .iter()
            .map(|t| {
                let name = tool_name(t).unwrap();
                let desc = t.get("description").and_then(Value::as_str).unwrap_or("");
                let raw = words(&format!("{name} {desc}"))
                    .into_iter()
                    .collect::<HashSet<_>>();
                let terms = raw.iter().map(|w| normalized(w)).collect::<HashSet<_>>();
                for term in &terms {
                    *freq.entry(term.clone()).or_default() += 1;
                }
                let name_terms = normalized_words(name);
                let preview: String = desc.chars().take(500).collect();
                let brief = normalized_words(&preview);
                (name, desc, raw, terms, name_terms, brief)
            })
            .collect();
        let mut matching = Vec::new();
        for (name, desc, raw, terms, names, brief) in indexed {
            let exact = usize::from(name.eq_ignore_ascii_case(query));
            let mut score = 0.0_f64;
            for w in &q {
                let mut best = 0.0_f64;
                for (position, v) in std::iter::once(w.as_str())
                    .chain(aliases(w).iter().copied())
                    .enumerate()
                {
                    if !terms.contains(v) {
                        continue;
                    }
                    let idf = (self.tools.len() as f64
                        / (1 + freq.get(v).copied().unwrap_or(0)) as f64)
                        .ln_1p();
                    let weight = (if position == 0 { 1.0 } else { 0.52 })
                        * idf
                        * (1.0
                            + if names.contains(v) { 5.0 } else { 0.0 }
                            + if brief.contains(v) { 1.0 } else { 0.0 })
                        + if names.contains(v) && action_term(w) {
                            7.0
                        } else {
                            0.0
                        };
                    best = best.max(weight);
                }
                score += best;
            }
            if score > 0.0 || exact > 0 || raw_query.iter().any(|term| raw.contains(term)) {
                matching.push((exact, score, name, desc));
            }
        }
        matching.sort_unstable_by(|a, b| {
            b.0.cmp(&a.0)
                .then_with(|| b.1.total_cmp(&a.1))
                .then(a.2.cmp(b.2))
        });
        let total = matching.len();
        let results:Vec<_>=matching.iter().skip(offset).take(limit.clamp(1,MAX_PAGE))
            .map(|(_,_,name,desc)|json!({"name":name,"description_preview":desc.chars().take(MAX_SUMMARY).collect::<String>()})).collect();
        let next = offset
            .checked_add(results.len())
            .filter(|n| *n < total && !results.is_empty());
        json!({"results":results,"total_matches":total,"authorized_catalog_size":self.tools.len(),
            "next_offset":next,"can_list_all":true,"ranking":"name_idf_action_alias_v1",
            "scope":"Lexical ranking hints only; not an authorization, semantic guarantee or invocation."})
    }

    /// Return the original complete schema/metadata, not a compressed approximation.
    pub fn get(&self, exact_name: &str) -> Option<&Value> {
        self.tools.iter().find(|t| tool_name(t) == Some(exact_name))
    }
}

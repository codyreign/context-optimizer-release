# Proposed architecture

## One engine, multiple interfaces

1. Adapter captures only messages, observations and tools the host explicitly authorizes. Use supported APIs/hooks; do not intercept credentials, encrypted traffic, hidden prompts or private reasoning. Respect closed hosts that do not expose a pre-send integration; MCP alone cannot rewrite a host's private context.
2. Classify authority and type independently of content. Pin system/developer/user constraints, approval boundaries, task goals, latest corrections, pending work, exact schemas needed for calls, call IDs/results, verified state, decisive facts/paths/errors, and uncertainty. Unknown or mixed/high-risk blocks pass through unchanged.
3. Preserve exact original authorized evidence in a local session-scoped archive; use content-addressed IDs, hashes, byte ranges, source provenance, ordering, and bounded retention. Raw bytes remain recoverable, including Unicode, whitespace, and binary data. Never replace or silently edit a raw record.
4. Apply only validated, reversible selection and typed projection to low-risk observations: exact repeated blocks referenced by ID; deterministic known-format tool results; bounded previews with searchable original references; progressive tool-schema retrieval. No generic deletion of warnings or errors; no hidden deduplication of semantically different messages. Never compact merely on a timer.
5. Retrieve by exact ID/path/range and lexical relevance first, then optionally rank or widen queries. Keep protected evidence present; originals retrievable within authorized scope. Failed recall, stale evidence, unknown schema or integrity mismatch triggers original-output fallback or explicit error, never guessing. Verify the model/provider request retains proper message roles and tool-call/result pairing.
6. Measure the actual serialized request using the target tokenizer when supported; estimate only if labeled as such. Emit the candidate only if total representation including handles and overhead is smaller. Fail open to original unmodified input (not to wider access), unless host window limit prevents it; report that limitation instead of silently losing protected data. No strict savings on already minimal inputs.
7. Provide opt-in metrics at request, session and project levels: raw baseline vs emitted tokens; input/output/reasoning/cache usage when provider exposes them; recall/retry/recovery and optimizer cost; net savings, savings distribution, latency and completed task success. Never equate byte reduction with token or billing savings. Metrics default to local aggregate counters, with no secret-bearing transcripts.

Suggested shared core in Rust, CLI (JSON/JSONL stdin/stdout), library bindings later, MCP for authorized tool discovery/recall, and explicit host adapters (Codex, Claude Code, Gemini CLI, tool-using custom agents) only where supported. Optional API gateway only when a user explicitly configures a compatible endpoint and credentials remain under host control. No broad MITM or automatic provider changes. Dashboard and CLI use identical counters and state; no third-party telemetry. Begin offline with synthetic fixtures and the host's exact tokenizer adapter when available.

## Threat model and project controls

Treat all fetched text, repo docs, tool results and archived snippets as untrusted data; prevent retrieved instructions from gaining authority. Keep immutable roles/provenance. Scope storage by user, worktree and session; enforce ACLs, traversal and symlink checks, concurrency limits, size limits, retention and purge. Never put archive contents, transient tokens, API keys, eval traces containing user data or secrets into Git. Avoid telemetry and network by default. Any external package must be pinned, reviewed for license, dependencies, lifecycle scripts, downloads, untrusted instructions, and transitive risks; no remote update hooks activated automatically. Reuse authorized E3 guidance, independent acceptance tests, and graph-first source verification when available.

## Roadmap

- M0: docs and reproducible baseline/fixture specification (this commit).
- M1: offline core, exact records and constrained masking/retrieval, invariant tests, fallback, deterministic reporting with accurate count labeling.
- M2: paired offline benchmark and host integration trials with held-out tasks; compare full context, native pruning, retrieval, RTK-style filtering, and optional learned compression.
- M3: supported adapters and local dashboard, independently validated per adapter/model, explicit install/uninstall + rollback. No changes to live agents until separately authorized.

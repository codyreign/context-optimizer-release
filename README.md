# Context Optimizer

**Give an AI agent the evidence it needs, without making it read everything.**

Local-first context optimization with a Rust engine, JSON CLI, and explicit Python host adapters. Retrieve exact evidence, keep originals recoverable, and measure results rather than assuming that fewer tokens means better performance.

![Architecture overview](assets/architecture.svg)

| Measured result | Evidence |
|---|---|
| **42.09% less provider input** | 56,540 to 32,740 tokens across two matched tasks; both correct |
| **95.82% less scoped source text** | 174,222 to 7,287 local text tokens in one actual development assignment |
| **20/20 vs 19/20** | Graded fields on one blinded log-reasoning comparison after identical clarification |

These are scoped measurements, not a guarantee of quality or cost reduction. Source-text counts and provider input are distinct.

## Quick start

Requires Rust 1.88+ and Python 3.10+. Cargo may need to retrieve pinned dependencies on a new machine. No provider credentials or model account are needed for the demo.

```sh
cargo build --release --locked
python -B examples/demo.py
cargo test --all-targets --locked
python -B -m unittest discover -s tests -p "*_test.py"
```

Use `--offline` if Cargo dependencies are cached. **AI agents:** read [AGENTS.md](AGENTS.md) first for setup, validation, and host integration.

## How it works

- Exact, reversible evidence references, typed local selection and bounded recall.
- Progressive tool discovery with exact authorized schema retrieval.
- Strict pass-through when an approved profile or complete-request counter is unavailable.
- Local feedback ledger separating measured usage from estimates and bytes.

## Benchmark results

![Provider input observations](assets/provider-input.svg)

![Measured source-text reduction](assets/source-text.svg)

A separate AI planning call increased total input by 14.4% in one otherwise-correct comparison. Local deterministic retrieval is preferable when adequate.

![Extra planner counterexample](assets/planner-counterexample.svg)

[Benchmark interpretation](docs/benchmarks.md) · [Actual numerical data](benchmarks/results/public-measurements.json) · [Evaluation protocol](docs/evaluation.md)

## Integrate and contribute

[Integration guide](docs/integration.md) · [Architecture](docs/architecture.md) · [Research](docs/research.md) · [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md)

The strict mode preserves original requests without a verified complete-request counter and validated task profile. Context Optimizer does not automatically modify current sessions, credentials, billing or host settings. Closed hosts require supported integration points; no universal interception mechanism is supplied. Manual scoped evidence retrieval has been tested in engineering workflows; automatic live conversation compression remains shadow-only.

**Private release review:** public license is pending owner selection; no license grant is implied by this snapshot.

# Measured evidence

The [machine-readable measurements](../benchmarks/results/public-measurements.json) preserve observed numerical results, while excluding private project names, raw source, prompts, account metadata and traces.

| Experiment | Measure | Reference | Focused |
|---|---|---:|---:|
| Two paired tasks | Actual provider input | 56,540 | 32,740 |
| First actual development task | Local source-text tokens | 174,222 | 7,287 |
| Extra model planner | Actual total provider input | 27,356 | 31,294 |
| Blinded comparison | Correct graded fields | 19/20 | 20/20 |

Both matched provider tasks passed an independent check; different cache states prevent inference of billing and universal latency savings. The source text rows use a conservative denominator of one full-source count per distinct digest within a task and count every delivered excerpt. Recorded developer checks and retries are not independent regrading or attribution to the optimizer. Provider totals are unavailable for these three tasks. The planner counterexample included both model calls. The blinded log result is one paired task with twenty fields after identical clarification, not twenty independent trials.

The offline demo, test suites and included synthetic harnesses can be run independently, but private historical inputs are not distributed and cannot be rerun from this redacted report. Use [evaluation](evaluation.md) to reproduce the methodology with your own representative evidence.

Presentation references: [Harness²](https://github.com/google-research/harness2), [LLMLingua](https://github.com/microsoft/LLMLingua), and [uv](https://github.com/astral-sh/uv). No upstream implementation is bundled here.

The optional exact-tokenizer benchmark requires an explicitly prepared local o200k_base vocabulary with the pinned digest in tokenized.py and the tiktoken package. It never downloads the vocabulary. The fresh checkout does not include private capture fixtures; fixture-dependent tests may be reported as skipped, not passed.

Regenerate all three numeric graphs with `python -B benchmarks/render_public_charts.py`; check them without modifying anything with `python -B benchmarks/render_public_charts.py --check`.

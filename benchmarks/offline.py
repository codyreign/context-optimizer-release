"""Deterministic offline CLI benchmark (synthetic inputs only, no model calls)."""
import argparse
import json
import statistics
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def invoke(exe, command, data):
    raw = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    started = time.perf_counter_ns()
    proc = subprocess.run([str(exe), command], input=raw, capture_output=True,
                          check=True, timeout=30)
    return json.loads(proc.stdout), (time.perf_counter_ns() - started) / 1e6


def fixture(n, mode):
    text = ("Test evidence: unicode Ω, paths src/file.rs:42, retained CRLF\r\n"
            "Values 1000001, 1000002, error and version 2. ") * 32
    records = [
        {"id": "system", "role": "system", "content": "Keep all constraints."},
        {"id": "user", "role": "user", "content": "Verify the source and exact result."}
    ]
    eligible = []
    for i in range(n):
        record = {"id": f"r{i}", "role": "tool", "tool_call_id": f"call{i}",
                  "source": "synthetic", "protected": mode == "protected",
                  "content": (text if mode != "unique" else text + str(i))}
        records.append(record)
        eligible.append(record["id"])
    records.append({"id":"correction", "role":"user",
                    "content":"Never omit a critical detail."})
    return {"request":{"model":"synthetic","messages":records},"replayable_ids":eligible}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--exe", type=Path, default=ROOT / "target" / "release" / ("context-optimizer.exe" if __import__("os").name == "nt" else "context-optimizer"))
    ap.add_argument("--repeats", type=int, default=7)
    args = ap.parse_args()
    reports = []
    for n, mode in [(1,"unique"),(50,"unique"),(50,"protected"),(10,"duplicate"),(100,"duplicate")]:
        source = fixture(n, mode)
        times = []
        for _ in range(args.repeats):
            plan, elapsed = invoke(args.exe, "preview", source)
            times.append(elapsed)
            restored, _ = invoke(args.exe,"restore",plan)
            assert restored["request"] == source["request"], "Recovery mismatch"
            assert plan["metrics"]["tokens_saved"] is None, "Bytes must not be called tokens"
        unchanged, _ = invoke(args.exe,"plan",source)
        assert unchanged["request"] == source["request"], "Strict path must pass through without exact counter"
        metrics = plan["metrics"]
        if mode in {"protected","unique"}:
            assert metrics["bytes_saved"] == 0
        reports.append({"case":mode,"observations":n,"baseline_bytes":metrics["baseline_bytes"],
                        "emitted_bytes":metrics["emitted_bytes"],
                        "byte_savings_pct":round(100*metrics["bytes_saved"]/metrics["baseline_bytes"],2),
                        "exact_roundtrip":True,"strict_unchanged":True,
                        "median_cli_ms":round(statistics.median(times),2)})
    print(json.dumps({"scope":"synthetic byte savings; NOT token or task-quality results","reports":reports},indent=2))


if __name__ == "__main__":
    main()

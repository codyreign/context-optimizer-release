"""Capture actual commands needed during development. No synthetic duplication.

Raw source, outputs and paths remain in ignored project-local storage.
Only project-scoped commands in the explicit allowlist can run.
"""
from __future__ import annotations
import argparse, hashlib, json, subprocess, time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
TRACE=ROOT/".local"/"real-line-delta-20261222"
COMMANDS={
    "test":["cargo","test","--offline","--locked","--all-targets"],
    "lint":["cargo","clippy","--offline","--locked","--all-targets","--","-D","warnings"],
    "diff":["git","diff","--","src/lib.rs","src/main.rs","src/delta.rs","tests/delta.rs"],
    "status":["git","status","--short","--branch"],
    "format-check":["cargo","fmt","--all","--","--check"],
    "release":["cargo","build","--release","--offline","--locked"],
    "metadata":["cargo","metadata","--offline","--locked","--format-version","1"],
}
def main():
    ap=argparse.ArgumentParser();ap.add_argument("stage");ap.add_argument("command",choices=COMMANDS);args=ap.parse_args()
    if not args.stage or not all(c.isalnum() or c in "-_" for c in args.stage):raise SystemExit("invalid stage")
    TRACE.mkdir(parents=True,exist_ok=True)
    f=TRACE/(args.stage+".json")
    if f.exists():raise SystemExit("trace stage already exists; no duplicate run")
    start=time.perf_counter_ns()
    proc=subprocess.run(COMMANDS[args.command],cwd=ROOT,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=120)
    raw=proc.stdout
    if len(raw)>4*1024*1024:raise SystemExit("output over capture limit")
    try: content=raw.decode('utf-8')
    except UnicodeDecodeError:content=None
    rawfile=TRACE/(args.stage+".raw")
    rawfile.write_bytes(raw)
    item={"stage":args.stage,"command":args.command,"args":COMMANDS[args.command],"returncode":proc.returncode,
          "elapsed_ms":round((time.perf_counter_ns()-start)/1e6,2),"sha256":hashlib.sha256(raw).hexdigest(),
          "raw_bytes":len(raw),"content":content}
    f.write_text(json.dumps(item,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps({k:v for k,v in item.items() if k!="content"}))
    # Preserve command status separately and print only useful final lines to the operator.
    if content is not None and args.command!="metadata":print("\n".join(content.splitlines()[-14:]).encode("ascii","backslashreplace").decode("ascii"))
    raise SystemExit(proc.returncode)
if __name__=="__main__":main()

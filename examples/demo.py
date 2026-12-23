"""Credential-free exact recovery and tool discovery example."""
import json,os,subprocess
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
exe=ROOT/"target"/"release"/("context-optimizer.exe" if os.name=="nt" else "context-optimizer")
def call(command,obj):
 return json.loads(subprocess.run([str(exe),command],input=json.dumps(obj).encode(),stdout=subprocess.PIPE,check=True,timeout=30).stdout)
body="Synthetic example observation with exact facts. "*100
req={"request":{"messages":[{"id":"u","role":"user","content":"Keep all constraints."},*[{ "id":f"r{i}","role":"tool","tool_call_id":f"c{i}","source":"example","protected":False,"content":body} for i in range(2)]]},"replayable_ids":["r0","r1"]}
assert call("plan",req)["request"]==req["request"]
preview=call("preview",req);assert call("restore",preview)["request"]==req["request"]
print("Strict fallback preserved the request; preview restored exactly.")
print(json.dumps(preview["metrics"],indent=2))
tools=[{"name":"find_document","description":"Find a document","inputSchema":{"type":"object","properties":{}}}]
print("Authorized tools discovered:",json.dumps(call("discover",{"tools":tools,"query":"document","offset":0,"limit":10})))

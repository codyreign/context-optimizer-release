"""Real local vocabulary token counts on synthetic JSON, not provider billing or reasoning."""
import hashlib
import json
import os
import sys
from pathlib import Path
from offline import fixture, invoke, ROOT

URL = "https://openaipublic.blob.core.windows.net/encodings/o200k_base.tiktoken"
SHA256 = "446a9538cb6c348e3516120d7c08b09f57c36495e2acfffe59a5bf8b0cfb1a2d"
CACHE = ROOT / ".local" / "tokenizer"
VOCAB = CACHE / hashlib.sha1(URL.encode("utf-8")).hexdigest()
class _LocalEncoding:
    """Verify and load the optional local vocabulary only when it is used."""
    _loaded = None
    def __getattr__(self, name):
        if self._loaded is None:
            if not VOCAB.is_file() or hashlib.sha256(VOCAB.read_bytes()).hexdigest() != SHA256:
                raise RuntimeError("Verified local vocabulary missing; no download attempted.")
            os.environ["TIKTOKEN_CACHE_DIR"] = str(CACHE)
            import tiktoken
            self._loaded = tiktoken.get_encoding("o200k_base")
        return getattr(self._loaded, name)

ENC = _LocalEncoding()
EXE = ROOT/"target"/"release"/("context-optimizer.exe" if os.name=="nt" else "context-optimizer")

def count(value):
    return len(ENC.encode_ordinary(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(",",":"))))

def main():
    cases = []
    for n,mode in [(1,"unique"),(50,"unique"),(50,"protected"),(10,"duplicate"),(100,"duplicate"),(100,"mixed")]:
        source=fixture(n,"duplicate" if mode=="mixed" else mode)
        if mode=="mixed":
            for i,rec in enumerate(source["request"]["messages"][2:-1]):
                if i>=50: rec["content"]+=f" different {i}"
        plan,_=invoke(EXE,"preview",source)
        recovered,_=invoke(EXE,"restore",plan)
        assert recovered["request"]==source["request"]
        b,p=count(source["request"]),count(plan["request"])
        if mode in {"unique","protected"}: assert b==p
        cases.append({"case":mode,"observations":n,"baseline_serialized_tokens":b,
                      "candidate_serialized_tokens":p,"saved_pct":round(100*(b-p)/b,2),
                      "exact_roundtrip":True})
    tools=[{"name":f"tool_{i:03}","description":f"Query synthetic catalog item {i}",
         "inputSchema":{"type":"object","properties":{"query":{"type":"string","description":"fixture field"},"limit":{"type":"integer","minimum":1,"maximum":100}},"required":["query"]}} for i in range(100)]
    discovered,_=invoke(EXE,"discover",{"tools":tools,"query":"tool_037","offset":0,"limit":1})
    selected,_=invoke(EXE,"get-tool",{"tools":tools,"name":"tool_037"})
    assert selected["tool"]==tools[37]
    baseline=count(tools)
    candidate=count(discovered)+count(selected)
    print(json.dumps({"scope":"o200k_base exact tokenization of normalized synthetic serialized JSON; excludes host framing, discovery invocation, retrieval, model reasoning and repeated turns; NOT provider total usage",
           "cases":cases,"discovery":{"full_catalog_tokens":baseline,"one_search_and_selected_schema_tokens":candidate,
          "saved_pct":round(100*(baseline-candidate)/baseline,2),"schema_exact":True}},indent=2))

if __name__=="__main__":
    main()

"""Experimental reversible table projection for valid typed JSON.

No AI, network, or arbitrary field dropping. Original bytes remain in an
explicit caller-local receipt/archive. JSON numbers with fractions/exponents,
duplicate keys, and reserved markers abstain because value fidelity is uncertain.
"""
from __future__ import annotations
import hashlib,json
from dataclasses import dataclass,field
MARK="__ctx_table_v1__"
MAX_BYTES=4*1024*1024

def unique(pairs):
    out={}
    for k,v in pairs:
        if k in out or k==MARK:raise ValueError("duplicate or reserved key")
        out[k]=v
    return out
def no_float(_):raise ValueError("noninteger number not supported")
def parse(raw):
    return json.loads(raw,object_pairs_hook=unique,parse_float=no_float,parse_constant=no_float)
def dump(v):return json.dumps(v,ensure_ascii=False,separators=(",",":"),allow_nan=False)

def fold(v):
    if isinstance(v,dict):return {k:fold(x) for k,x in v.items()}
    if isinstance(v,list):
        expanded=[fold(x) for x in v]
        if len(expanded)>=3 and all(isinstance(x,dict) for x in expanded):
            keys=list(expanded[0])
            if keys and all(set(x)==set(keys) for x in expanded):
                table={MARK:{"keys":keys,"rows":[[x[k] for k in keys] for x in expanded]}}
                if len(dump(table).encode())<len(dump(expanded).encode()):return table
        return expanded
    return v

def unfold(v):
    if isinstance(v,list):return [unfold(x) for x in v]
    if isinstance(v,dict):
        if MARK in v:
            if len(v)!=1 or not isinstance(v[MARK],dict):raise ValueError("invalid table")
            body=v[MARK]
            if set(body)!={"keys","rows"}:raise ValueError("invalid table fields")
            keys=body["keys"];rows=body["rows"]
            if not isinstance(keys,list) or not keys or not all(isinstance(k,str) and k!=MARK for k in keys) or len(set(keys))!=len(keys) or not isinstance(rows,list):raise ValueError("invalid table")
            out=[]
            for row in rows:
                if not isinstance(row,list) or len(row)!=len(keys):raise ValueError("invalid row")
                out.append(dict(zip(keys,[unfold(x) for x in row])))
            return out
        return {k:unfold(x) for k,x in v.items()}
    return v
@dataclass(repr=False)
class Projection:
    visible:str
    raw:bytes=field(repr=False)
    digest:str
    candidate_digest:str
    folded:bool
    reason:str
    def recover(self):
        if hashlib.sha256(self.raw).hexdigest()!=self.digest:raise ValueError("raw integrity")
        if hashlib.sha256(self.visible.encode()).hexdigest()!=self.candidate_digest:raise ValueError("candidate integrity")
        if self.folded and unfold(json.loads(self.visible))!=parse(self.raw):raise ValueError("value mismatch")
        return self.raw

def project(raw:bytes)->Projection:
    digest=hashlib.sha256(raw).hexdigest()
    text=raw.decode("utf-8")  # invalid UTF-8 must be handled by caller as opaque bytes
    def original(reason):return Projection(text,raw,digest,digest,False,reason)
    if len(raw)>MAX_BYTES:return original("input_limit")
    try:
        parsed=parse(text)
        compressed=fold(parsed)
        visible=dump(compressed)
        if unfold(compressed)!=parsed:return original("value_mismatch")
        if len(visible.encode())>=len(raw):return original("no_byte_savings")
        return Projection(visible,raw,digest,hashlib.sha256(visible.encode()).hexdigest(),True,"typed_json_projection")
    except (ValueError,RecursionError,TypeError):return original("unsupported_or_ambiguous_json")

"""Exact bounded queries on immutable delimited string tables.

Opt-in caller-owned evidence, no model or network, no type inference, no evaluation
of expressions and no implicit omission. Authorization/recency is host-supplied.
The original bytes remain recallable; unsupported input or output fails closed.
"""
from __future__ import annotations
import csv
import io
import copy
import hashlib
import json
import re
from collections import Counter

MAX_BYTES=16*1024*1024
MAX_ROWS=100_000
MAX_CELLS=1_000_000
MAX_COLUMNS=128
MAX_CELL_BYTES=64*1024
MAX_RESULTS=256
MAX_OUTPUT=128*1024
_SOURCE_ID=re.compile(r"[A-Za-z0-9_-]{1,64}\Z")

class DelimitedUnavailable(ValueError):pass

def _canonical(v):
    try:return json.dumps(v,sort_keys=True,ensure_ascii=False,separators=(",",":"),allow_nan=False).encode("utf-8")
    except (ValueError,TypeError,UnicodeError,RecursionError):raise DelimitedUnavailable("invalid_query_value") from None

class DelimitedEvidence:
    __slots__=("_id","_raw","_sha","_columns","_positions","_rows","_dialect","_has_header")
    def __init__(self,source_id,raw,*,columns,dialect,has_header=False,authorized):
        if (authorized is not True or type(source_id) is not str or not _SOURCE_ID.fullmatch(source_id)
            or type(raw) is not bytes or len(raw)>MAX_BYTES or type(columns) is not list
            or not 1<=len(columns)<=MAX_COLUMNS or any(type(c) is not str or not c or len(c)>128 for c in columns)
            or len(set(columns))!=len(columns) or dialect not in ("literal_tsv","csv") or type(has_header) is not bool):
            raise DelimitedUnavailable("unsupported_or_unauthorized_source")
        try:
            text=raw.decode("utf-8")
            if "\x00" in text:raise DelimitedUnavailable("nul_source")
            if dialect=="csv":
                iterator=csv.reader(io.StringIO(text,newline=""),strict=True)
            else:
                def literal_rows():
                    # Match ordinary LF/CRLF line records and literal tab boundaries.
                    for line in io.StringIO(text,newline="\n"):
                        if line.endswith("\n"):line=line[:-1]
                        if line.endswith("\r"):line=line[:-1]
                        if "\r" in line:raise DelimitedUnavailable("unsupported_tsv_record")
                        yield line.split("\t")
                iterator=literal_rows()
            if has_header:
                first=next(iterator,None)
                if first!=columns:raise DelimitedUnavailable("header_mismatch")
            rows=[]
            for row in iterator:
                if len(rows)>=MAX_ROWS or (len(rows)+1)*len(columns)>MAX_CELLS or len(row)!=len(columns) or any(len(c.encode("utf-8"))>MAX_CELL_BYTES for c in row):
                    raise DelimitedUnavailable("invalid_row_or_source_limit")
                rows.append(tuple(row))
        except DelimitedUnavailable:raise
        except (UnicodeError,csv.Error,ValueError,TypeError):raise DelimitedUnavailable("invalid_delimited_source") from None
        self._id=source_id;self._raw=raw;self._sha=hashlib.sha256(raw).hexdigest()
        self._columns=tuple(columns);self._positions={c:i for i,c in enumerate(columns)}
        self._rows=tuple(rows);self._dialect=dialect;self._has_header=has_header

    @property
    def sha256(self):return self._sha
    def recall(self,sha):
        if sha!=self._sha:raise DelimitedUnavailable("source_digest_mismatch")
        return self._raw

    def _fields(self,fields):
        if (type(fields) is not list or not 1<=len(fields)<=MAX_COLUMNS or any(type(f) is not str or f not in self._positions for f in fields)
            or len(set(fields))!=len(fields)):
            raise DelimitedUnavailable("unknown_or_duplicate_fields")
        return [self._positions[f] for f in fields]

    def _predicates(self,where):
        if type(where) is not list or len(where)>8:raise DelimitedUnavailable("invalid_predicates")
        parsed=[]
        for p in where:
            if type(p) is not dict or type(p.get("field")) is not str or p["field"] not in self._positions:
                raise DelimitedUnavailable("unknown_predicate_field")
            op=p.get("op")
            if op in ("eq","neq"):
                if set(p)!={"field","op","value"} or type(p["value"]) is not str or len(_canonical(p["value"]))>MAX_CELL_BYTES:
                    raise DelimitedUnavailable("invalid_exact_predicate")
                parsed.append((self._positions[p["field"]],op,p["value"]))
            elif op in ("empty","nonempty"):
                if set(p)!={"field","op"}:raise DelimitedUnavailable("invalid_empty_predicate")
                parsed.append((self._positions[p["field"]],op,""))
            else:raise DelimitedUnavailable("unsupported_predicate")
        return parsed

    def query(self,q,*,max_output_bytes=MAX_OUTPUT):
        if type(q) is not dict or type(max_output_bytes) is not int or not 1<=max_output_bytes<=MAX_OUTPUT:
            raise DelimitedUnavailable("invalid_query")
        op=q.get("op")
        allowed={"count":{"op","where"},"select":{"op","where","fields","offset","limit"},"group_count":{"op","where","by","offset","limit"}}
        if type(op) is not str or op not in allowed or set(q)-allowed[op]:
            raise DelimitedUnavailable("unsupported_query")
        predicates=self._predicates(q.get("where",[]))
        def matches(row):
            for i,kind,val in predicates:
                if kind in ("eq","empty") and row[i]!=val:return False
                if kind in ("neq","nonempty") and row[i]==val:return False
            return True
        positions=[]
        offset=q.get("offset",0);limit=q.get("limit",50)
        if type(offset) is not int or offset<0 or type(limit) is not int or not 1<=limit<=MAX_RESULTS:
            raise DelimitedUnavailable("invalid_paging")
        if op=="select":positions=self._fields(q.get("fields"))
        if op=="group_count":positions=self._fields(q.get("by"))
        if op=="group_count" and len(positions)>4:raise DelimitedUnavailable("group_key_limit")
        count=0;rows=[];groups=Counter()
        for i,row in enumerate(self._rows):
            if not matches(row):continue
            if op=="select" and offset<=count<offset+limit:
                rows.append({"index":i,"values":[row[j] for j in positions]})
            if op=="group_count":groups[tuple(row[j] for j in positions)]+=1
            count+=1
        if op=="count":result={"matched_rows":count}
        elif op=="select":
            result={"matched_rows":count,"fields":copy.deepcopy(q["fields"]),"rows":rows,
                    "next_offset":offset+len(rows) if offset+len(rows)<count and rows else None}
        else:
            ordered=sorted(groups.items(),key=lambda x:(-x[1],x[0]))
            selected=ordered[offset:offset+limit]
            result={"matched_rows":count,"by":copy.deepcopy(q["by"]),"total_groups":len(ordered),
                    "groups":[{"values":list(k),"count":n} for k,n in selected],
                    "next_offset":offset+len(selected) if offset+len(selected)<len(ordered) and selected else None,
                    "ordering":"count_desc_values_lexical"}
        receipt={"source_id":self._id,"source_sha256":self._sha,"dialect":self._dialect,
                 "has_header":self._has_header,"columns":list(self._columns),"source_rows":len(self._rows),
                 "query":copy.deepcopy(q),"result":result,
                 "scope":"Exact string cells; empty means zero-length only; no numeric inference or semantic relevance guarantee."}
        if len(_canonical(receipt))>max_output_bytes:raise DelimitedUnavailable("output_limit_requires_narrower_query")
        return receipt

    def verify(self,receipt):
        if type(receipt) is not dict:return False
        try:return _canonical(self.query(receipt["query"]))==_canonical(receipt)
        except (DelimitedUnavailable,KeyError,ValueError,TypeError,RecursionError):return False
    def query_program(self,steps,*,max_output_bytes=MAX_OUTPUT):
        """Bounded explicit sequential queries with shared provenance.

        A later exact eq/neq predicate may bind the value of an actually returned
        prior group, with the same named group field. No arbitrary expression or
        result-derived operation is executed. The caller retains the original
        program; its digest binds the returned compact envelope.
        """
        if (type(steps) is not list or not 1<=len(steps)<=8 or type(max_output_bytes) is not int
            or not 1<=max_output_bytes<=MAX_OUTPUT):
            raise DelimitedUnavailable("invalid_program_bounds")
        encoded=_canonical(steps)
        if len(encoded)>MAX_OUTPUT:raise DelimitedUnavailable("program_input_limit")
        receipts=[]
        for step in steps:
            if type(step) is not dict:raise DelimitedUnavailable("invalid_program_step")
            q=copy.deepcopy(step)
            predicates=q.get("where",[])
            if type(predicates) is not list or len(predicates)>8:raise DelimitedUnavailable("invalid_program_predicates")
            for predicate in predicates:
                if type(predicate) is not dict:raise DelimitedUnavailable("invalid_program_predicate")
                if "value_from" not in predicate:continue
                if set(predicate)!={"field","op","value_from"} or predicate["op"] not in ("eq","neq"):
                    raise DelimitedUnavailable("unsupported_program_binding")
                binding=predicate.pop("value_from")
                if type(binding) is not dict or set(binding)!={"step","group","field"}:
                    raise DelimitedUnavailable("invalid_program_binding")
                index,group,field=binding["step"],binding["group"],binding["field"]
                if (type(index) is not int or not 0<=index<len(receipts) or type(group) is not int or group<0
                    or type(field) is not str or field!=predicate["field"]):
                    raise DelimitedUnavailable("binding_requires_prior_named_group")
                prior=receipts[index]
                by=prior["result"].get("by",[])
                groups=prior["result"].get("groups",[])
                if prior["query"]["op"]!="group_count" or field not in by or group>=len(groups):
                    raise DelimitedUnavailable("binding_group_not_returned")
                predicate["value"]=groups[group]["values"][by.index(field)]
            receipts.append(self.query(q))
        common={k:v for k,v in receipts[0].items() if k not in {"query","result"}}
        compact={"source":common,"program_sha256":hashlib.sha256(encoded).hexdigest(),
                 "steps":[{"query":r["query"],"result":r["result"]} for r in receipts]}
        if len(_canonical(compact))>max_output_bytes:
            raise DelimitedUnavailable("program_output_limit_requires_narrower_query")
        return compact

    def verify_program(self,program,receipt):
        if type(receipt) is not dict:return False
        try:return _canonical(self.query_program(program))==_canonical(receipt)
        except (DelimitedUnavailable,ValueError,TypeError,KeyError,RecursionError):return False

    def expand_program(self,program,receipt):
        """Return each exact normalized receipt only after full re-verification."""
        if not self.verify_program(program,receipt):raise DelimitedUnavailable("invalid_program_receipt")
        return [{**copy.deepcopy(receipt["source"]),**copy.deepcopy(step)} for step in receipt["steps"]]

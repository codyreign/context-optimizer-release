"""Caller-local exact structured evidence views (experimental, explicit use only).

No model, ranking, network, hidden filtering or automatic omission. A caller
must explicitly authorize access to one immutable evidence object and request
a bounded query. Full original bytes remain available to that caller. A view is
not proof of task relevance. Unsupported or ambiguous input raises
ViewUnavailable; the host must use its original request or explicit retrieval.
"""
from __future__ import annotations
import copy
import hashlib
import json
import re
from table_projection import parse, dump, MAX_BYTES

MAX_QUERIES=32
MAX_ROWS=20_000
MAX_PREDICATES=8
MAX_RESULTS=256
MAX_OUTPUT=128*1024
_SOURCE_ID=re.compile(r"[A-Za-z0-9_-]{1,64}\Z")
_INDEX=re.compile(r"(?:0|[1-9][0-9]{0,5})\Z")

class ViewUnavailable(ValueError):
    """No partial query result is safe to emit."""

def _pointer(path):
    if type(path) is not str or len(path)>512 or (path and not path.startswith("/")):
        raise ViewUnavailable("invalid_pointer")
    if not path:return []
    parts=path[1:].split("/")
    if len(parts)>32:raise ViewUnavailable("pointer_limit")
    for part in parts:
        if re.search(r"~(?![01])",part):raise ViewUnavailable("invalid_pointer_escape")
    return [p.replace("~1","/").replace("~0","~") for p in parts]

def _at(node,path):
    for part in _pointer(path):
        if type(node) is dict and part in node:node=node[part]
        elif type(node) is list and _INDEX.fullmatch(part) and int(part)<len(node):
            node=node[int(part)]
        else:raise ViewUnavailable("missing_or_noncanonical_path")
    return node

def _array(node,path):
    arr=_at(node,path)
    if type(arr) is not list or len(arr)>MAX_ROWS:
        raise ViewUnavailable("unsupported_or_oversize_array")
    return arr

def _canonical(value):
    # Compare JSON types exactly: True and 1 are different, key order is not meaning.
    try:return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False).encode()
    except (ValueError,TypeError,UnicodeError,RecursionError):raise ViewUnavailable("invalid_json_value") from None

def _exact(a,b):
    return _canonical(a)==_canonical(b)

class EvidenceView:
    __slots__=("_source_id","_raw")
    def __init__(self,source_id,raw):
        if type(source_id) is not str or not _SOURCE_ID.fullmatch(source_id):
            raise ViewUnavailable("invalid_source_id")
        if type(raw) is not bytes or len(raw)>MAX_BYTES:
            raise ViewUnavailable("unsupported_source")
        try:
            value=parse(raw.decode("utf-8"))
            _canonical(value)  # Reject ambiguous/unencodable nested values.
        except (ValueError,UnicodeError,TypeError,RecursionError):
            raise ViewUnavailable("unsupported_or_ambiguous_source") from None
        self._source_id=source_id
        self._raw=raw

    @property
    def sha256(self):
        return hashlib.sha256(self._raw).hexdigest()

    def recall(self,source_sha256):
        if source_sha256!=self.sha256:raise ViewUnavailable("source_digest_mismatch")
        return self._raw

    def query(self,queries,*,max_matches=MAX_RESULTS,max_output_bytes=MAX_OUTPUT):
        if (type(queries) is not list or not 1<=len(queries)<=MAX_QUERIES
            or type(max_matches) is not int or not 1<=max_matches<=MAX_RESULTS
            or type(max_output_bytes) is not int or not 1<=max_output_bytes<=MAX_OUTPUT):
            raise ViewUnavailable("invalid_query_bounds")
        # Reparse original immutable bytes; no mutable caller result is reused.
        node=parse(self._raw.decode("utf-8"))
        results=[]
        used=0
        def add_result(result):
            nonlocal used
            used+=len(_canonical(result))
            if used>max_output_bytes:
                raise ViewUnavailable("output_limit_requires_full_or_bounded_query")
            results.append(result)
        for q in queries:
            if type(q) is not dict or not isinstance(q.get("op"),str):
                raise ViewUnavailable("invalid_query")
            op=q["op"];path=q.get("path")
            if op in ("at","count"):
                if set(q)!={"op","path"}:raise ViewUnavailable("invalid_query_fields")
                value=_at(node,path) if op=="at" else len(_array(node,path))
                add_result({"op":op,"path":path,"value":value})
                continue
            if op!="select" or set(q)!={"op","path","where"}:
                raise ViewUnavailable("unsupported_query")
            arr=_array(node,path);pred=q["where"]
            if type(pred) is not list or len(pred)>MAX_PREDICATES:
                raise ViewUnavailable("invalid_predicates")
            for p in pred:
                if type(p) is not dict or set(p)!={"path","op","value"} or p["op"] not in ("eq","contains"):
                    raise ViewUnavailable("invalid_predicate")
                _pointer(p["path"]);_canonical(p["value"])
            matches=[]
            for i,row in enumerate(arr):
                # Evaluate all configured predicates even when an earlier one fails,
                # so schema drift cannot invisibly exclude a row.
                checks=[]
                for p in pred:
                    field=_at(row,p["path"])
                    if p["op"]=="eq":checks.append(_exact(field,p["value"]))
                    else:
                        if type(field) is not list:raise ViewUnavailable("contains_requires_array")
                        checks.append(any(_exact(x,p["value"]) for x in field))
                if all(checks):
                    if len(matches)>=max_matches:
                        raise ViewUnavailable("match_limit_requires_full_or_bounded_query")
                    matches.append({"path":f"{path}/{i}","value":row})
            add_result({"op":"select","path":path,"scanned_count":len(arr),
                "matched_count":len(matches),"matches":matches})
        result={"source_id":self._source_id,"source_sha256":self.sha256,
                "queries":copy.deepcopy(queries),"results":results,
                "max_matches":max_matches,"max_output_bytes":max_output_bytes,
                "scope":"explicit exact view only; complete original retained"}
        if len(_canonical(result))>max_output_bytes:
            raise ViewUnavailable("output_limit_requires_full_or_bounded_query")
        return result

    def verify(self,result):
        try:
            if result.get("source_id")!=self._source_id or result.get("source_sha256")!=self.sha256:
                return False
            new=self.query(result["queries"],max_matches=result["max_matches"],max_output_bytes=result["max_output_bytes"])
            return _exact(new,result)
        except (ValueError,TypeError,KeyError,AttributeError,RecursionError):
            return False

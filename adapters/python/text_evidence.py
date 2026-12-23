"""Exact local text evidence search and recall; never automatically summarize.

The host supplies authorized immutable UTF-8 bytes and current source scope.
Search is literal, optionally case-insensitive; output preserves original LF/CRLF
and line numbers. No regex execution, external instructions, filesystem or network.
"""
from __future__ import annotations
import copy
import hashlib
import io
import json
import re

MAX_BYTES=16*1024*1024
MAX_LINES=100_000
MAX_LINE_BYTES=64*1024
MAX_RESULTS=128
MAX_CONTEXT=32
MAX_RANGE=400
MAX_OUTPUT=128*1024
_SOURCE_ID=re.compile(r"[A-Za-z0-9_-]{1,64}\Z")

class TextEvidenceUnavailable(ValueError):pass

def _canon(value):
    try:return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False).encode()
    except (UnicodeError,ValueError,TypeError,RecursionError):raise TextEvidenceUnavailable("invalid_value") from None

class TextEvidence:
    __slots__=("_id","_raw","_sha","_lines")
    def __init__(self,source_id,raw,*,authorized):
        if (authorized is not True or type(source_id) is not str or not _SOURCE_ID.fullmatch(source_id)
            or type(raw) is not bytes or len(raw)>MAX_BYTES):
            raise TextEvidenceUnavailable("unsupported_or_unauthorized_source")
        try:
            text=raw.decode("utf-8")
            lines=[]
            for line in io.StringIO(text,newline="\n"):
                if len(lines)>=MAX_LINES or len(line.encode("utf-8"))>MAX_LINE_BYTES:
                    raise TextEvidenceUnavailable("line_or_count_limit")
                # LF/CRLF retained exactly, arbitrary embedded CR is unsupported.
                body=line[:-2] if line.endswith("\r\n") else line[:-1] if line.endswith("\n") else line
                if "\r" in body or "\x00" in body:raise TextEvidenceUnavailable("unsupported_line_encoding")
                lines.append(line)
        except UnicodeError:raise TextEvidenceUnavailable("invalid_utf8") from None
        self._id=source_id;self._raw=raw;self._sha=hashlib.sha256(raw).hexdigest();self._lines=tuple(lines)
    @property
    def sha256(self):return self._sha
    def recall(self,sha):
        if sha!=self._sha:raise TextEvidenceUnavailable("source_digest_mismatch")
        return self._raw
    def _range(self,first,last):
        if type(first) is not int or type(last) is not int or not 1<=first<=last<=len(self._lines) or last-first+1>MAX_RANGE:
            raise TextEvidenceUnavailable("invalid_line_range")
        return {"first":first,"last":last,"text":"".join(self._lines[first-1:last])}
    def query(self,q,*,max_output_bytes=MAX_OUTPUT):
        if type(q) is not dict or type(max_output_bytes) is not int or not 1<=max_output_bytes<=MAX_OUTPUT:
            raise TextEvidenceUnavailable("invalid_query")
        op=q.get("op")
        if op=="range":
            if set(q)!={"op","first","last"}:raise TextEvidenceUnavailable("invalid_range_fields")
            result=self._range(q["first"],q["last"])
        elif op=="search":
            if set(q)-{"op","patterns","case_sensitive","before","after","offset","limit"}:
                raise TextEvidenceUnavailable("invalid_search_fields")
            patterns=q.get("patterns");case=q.get("case_sensitive",True)
            before=q.get("before",0);after=q.get("after",0);offset=q.get("offset",0);limit=q.get("limit",50)
            if (type(patterns) is not list or not 1<=len(patterns)<=8 or type(case) is not bool or
                type(before) is not int or not 0<=before<=MAX_CONTEXT or type(after) is not int or not 0<=after<=MAX_CONTEXT or
                type(offset) is not int or offset<0 or type(limit) is not int or not 1<=limit<=MAX_RESULTS):
                raise TextEvidenceUnavailable("invalid_search_bounds")
            tests=[]
            for p in patterns:
                if type(p) is not dict or set(p)!={"mode","text"} or p.get("mode") not in ("contains","prefix","suffix","equals") or type(p.get("text")) is not str or not p["text"] or len(_canon(p["text"]))>1024 or "\n" in p["text"] or "\r" in p["text"]:
                    raise TextEvidenceUnavailable("invalid_literal_pattern")
                tests.append((p["mode"],p["text"] if case else p["text"].casefold()))
            def hit(line,mode,value):
                if mode=="contains":return value in line
                if mode=="prefix":return line.startswith(value)
                if mode=="suffix":return line.endswith(value)
                return line==value
            anchors=[];count=0
            for i,line in enumerate(self._lines,1):
                body=line[:-2] if line.endswith("\r\n") else line[:-1] if line.endswith("\n") else line
                if not case:body=body.casefold()
                if not any(hit(body,mode,value) for mode,value in tests):continue
                if offset<=count<offset+limit:anchors.append(i)
                count+=1
            spans=[]
            for i in anchors:
                first,last=max(1,i-before),min(len(self._lines),i+after)
                if spans and first<=spans[-1][1]+1:
                    spans[-1]=(spans[-1][0],max(spans[-1][1],last))
                else:spans.append((first,last))
            # Split rather than silently omit if merged requested windows exceed a single range.
            windows=[]
            for first,last in spans:
                while first<=last:
                    end=min(last,first+MAX_RANGE-1);windows.append(self._range(first,end));first=end+1
            result={"matched_lines":count,"anchors":anchors,"windows":windows,
                    "next_offset":offset+len(anchors) if anchors and offset+len(anchors)<count else None}
        else:raise TextEvidenceUnavailable("unsupported_query")
        receipt={"source_id":self._id,"source_sha256":self._sha,"source_lines":len(self._lines),
                 "query":copy.deepcopy(q),"result":result,
                 "scope":"Exact literal line matches; omitted lines remain available. Not a semantic log parser or diagnosis."}
        if len(_canon(receipt))>max_output_bytes:raise TextEvidenceUnavailable("output_limit_requires_narrower_query")
        return receipt
    def verify(self,receipt):
        if type(receipt) is not dict:return False
        try:return _canon(self.query(receipt["query"]))==_canon(receipt)
        except (TextEvidenceUnavailable,KeyError,ValueError,TypeError,RecursionError):return False

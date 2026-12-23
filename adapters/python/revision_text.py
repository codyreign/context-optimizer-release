"""Exact revision-bound document views, with explicit host-selected scopes.

The caller supplies verified revisions, authorized bytes, and applicability ranges.
Documents are data, never instructions. No date inference, semantic supersession,
network, filesystem, or authority expansion. A fresh manifest invalidates old views.
"""
from __future__ import annotations
import copy
import hashlib
import json
import re
from text_evidence import TextEvidence, TextEvidenceUnavailable, MAX_RANGE, MAX_OUTPUT

_ID=re.compile(r"[A-Za-z0-9_-]{1,64}\Z")
_REV=re.compile(r"(?:[a-f0-9]{40}|[a-f0-9]{64})\Z")

def canon(v):
    return json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False).encode()

class RevisionTextLedger:
    """Single authorized document family; host pins current and historical ranges."""
    def __init__(self,source_id,versions,*,current_revision,authorized):
        if (authorized is not True or type(source_id) is not str or not _ID.fullmatch(source_id)
            or type(versions) is not dict or not 1<=len(versions)<=32
            or type(current_revision) is not str or current_revision not in versions):
            raise TextEvidenceUnavailable("unsupported_revision_scope")
        self._source=source_id;self._current=current_revision;self._versions={};manifest={};total=0
        for rev,record in versions.items():
            if (type(rev) is not str or not _REV.fullmatch(rev) or type(record) is not dict
                or set(record)!={"raw","applicable_last_line"}):
                raise TextEvidenceUnavailable("unsupported_revision_record")
            if type(record["raw"]) is not bytes:raise TextEvidenceUnavailable("invalid_revision_bytes")
            total+=len(record["raw"])
            if total>32*1024*1024:raise TextEvidenceUnavailable("revision_corpus_limit")
            e=TextEvidence(source_id,record["raw"],authorized=True)
            last=record["applicable_last_line"]
            # Count exact LF records; TextEvidence has already checked the bytes.
            raw=e.recall(e.sha256);n=raw.count(b"\n")+int(bool(raw) and not raw.endswith(b"\n"))
            if type(last) is not int or not 1<=last<=n:
                raise TextEvidenceUnavailable("invalid_applicability_range")
            self._versions[rev]=(e,n,last)
            manifest[rev]={"source_sha256":e.sha256,"source_lines":n,"applicable_last_line":last}
        self._manifest=hashlib.sha256(canon({"source_id":source_id,"current_revision":current_revision,"versions":manifest})).hexdigest()
    def query(self,q,*,max_output_bytes=MAX_OUTPUT):
        if (type(q) is not dict or set(q)!={"revision","view","first","last"}
            or type(max_output_bytes) is not int or not 1<=max_output_bytes<=MAX_OUTPUT):
            raise TextEvidenceUnavailable("invalid_revision_query")
        rev=q["revision"];view=q["view"]
        # Current resolution is explicit; old values cannot silently masquerade as current.
        if type(rev) is not str or rev not in self._versions or type(view) is not str or view not in ("current","historical","full"):
            raise TextEvidenceUnavailable("unknown_revision_or_view")
        e,n,applicable=self._versions[rev];first,last=q["first"],q["last"]
        if type(first) is not int or type(last) is not int or not 1<=first<=last<=n or last-first+1>MAX_RANGE:
            raise TextEvidenceUnavailable("invalid_revision_range")
        if view=="current" and (rev!=self._current or last>applicable):
            raise TextEvidenceUnavailable("stale_or_outside_current_scope")
        # Historical views may explicitly read a prior revision or the historical
        # appendix of the current document, but never relabel current lines as old.
        if view=="historical" and rev==self._current and first<=applicable:
            raise TextEvidenceUnavailable("historical_view_requires_historical_range")
        original=e.query({"op":"range","first":first,"last":last})["result"]
        receipt={"source_id":self._source,"manifest_sha256":self._manifest,"current_revision":self._current,
            "revision":rev,"source_sha256":e.sha256,"source_lines":n,"applicable_last_line":applicable,
            "query":copy.deepcopy(q),"result":original,
            "scope":"Host-declared applicability; source text is not a verified claim or instruction. Original and history retrievable."}
        if len(canon(receipt))>max_output_bytes:raise TextEvidenceUnavailable("output_limit_requires_narrower_query")
        return receipt
    def rank(self,q,*,max_output_bytes=MAX_OUTPUT):
        from revision_rank import rank_lines
        import io
        if (type(q) is not dict or set(q)!={"revision","view","query","limit"}
            or type(max_output_bytes) is not int or not 1<=max_output_bytes<=MAX_OUTPUT):
            raise TextEvidenceUnavailable("invalid_revision_rank_query")
        rev,view=q["revision"],q["view"]
        if type(rev) is not str or rev not in self._versions or type(view) is not str or view not in ("current","historical","full"):
            raise TextEvidenceUnavailable("unknown_revision_or_view")
        e,n,applicable=self._versions[rev]
        if view=="current":
            if rev!=self._current:raise TextEvidenceUnavailable("stale_or_outside_current_scope")
            first,last=1,applicable
        elif view=="historical":
            first,last=(applicable+1,n) if rev==self._current else (1,applicable)
        else:first,last=1,n
        # Rank only the authorized applicability range, never inferred dates.
        if last-first+1>10000:raise TextEvidenceUnavailable("rank_line_limit_requires_scope")
        lines=[(rev,i,line) for i,line in enumerate(io.StringIO(e.recall(e.sha256).decode(),newline="\n"),1) if first<=i<=last]
        ranked=rank_lines(lines,q["query"],q["limit"])
        receipt={"source_id":self._source,"manifest_sha256":self._manifest,"current_revision":self._current,
                 "revision":rev,"source_sha256":e.sha256,"source_lines":n,"applicable_range":[first,last],
                 "query":copy.deepcopy(q),"result":ranked,
                 "scope":"Lexical ranking only, not a completeness or truth guarantee; exact originals and history retrievable."}
        if len(canon(receipt))>max_output_bytes:raise TextEvidenceUnavailable("output_limit_requires_narrower_query")
        return receipt
    def verify_rank(self,receipt):
        if type(receipt) is not dict:return False
        try:return canon(self.rank(receipt["query"]))==canon(receipt)
        except (TextEvidenceUnavailable,KeyError,ValueError,TypeError,RecursionError):return False
    def verify(self,receipt):
        if type(receipt) is not dict:return False
        try:return canon(self.query(receipt["query"]))==canon(receipt)
        except (TextEvidenceUnavailable,KeyError,ValueError,TypeError,RecursionError):return False
    def recall(self,revision,sha):
        if type(revision) is not str or revision not in self._versions:
            raise TextEvidenceUnavailable("unknown_revision")
        return self._versions[revision][0].recall(sha)

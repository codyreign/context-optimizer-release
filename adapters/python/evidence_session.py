"""Experimental local host adapter enforcing scope, freshness and exact fallback.

The caller owns authority and original request. These are local process
boundaries, not a user/authentication or remote access-control mechanism.
No semantic guarantee: a validated, explicitly opted-in host profile and a
trusted full-request token counter are required before any candidate is emitted.
"""
from __future__ import annotations
import copy
import hashlib
import json
import re
import secrets
from dataclasses import dataclass,asdict
from evidence_view import EvidenceView, ViewUnavailable

_ID=re.compile(r"[A-Za-z0-9_-]{1,64}\Z")
def _canonical(v):
    return json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False).encode()
def _equal(a,b):return _canonical(a)==_canonical(b)
def _valid_id(v):return type(v) is str and _ID.fullmatch(v) is not None
def _bound(v,upper):return type(v) is int and 1<=v<=upper
class SessionUnavailable(ViewUnavailable):pass

@dataclass(frozen=True)
class SourceRef:
    session_id:str
    source_id:str
    revision:int
    sha256:str

class EvidenceSession:
    def __init__(self,*,max_sources=128,max_bytes=16*1024*1024,max_views=64,max_view_bytes=512*1024):
        if not all((_bound(max_sources,1024),_bound(max_bytes,64*1024*1024),
                    _bound(max_views,256),_bound(max_view_bytes,4*1024*1024))):
            raise SessionUnavailable("invalid_session_bounds")
        self._id=secrets.token_hex(16)
        self._max_sources=max_sources;self._max_bytes=max_bytes
        self._max_views=max_views;self._max_view_bytes=max_view_bytes
        self._records={};self._latest={};self._revision={};self._bytes=0
        self._generation=0;self._views=0;self._view_bytes=0;self._issued=set()
    def stats(self):
        return {"captured_sources":len(self._records),"source_bytes":self._bytes,
                "successful_views":self._views,"view_bytes":self._view_bytes,
                "generation":self._generation}
    def capture(self,source_id,raw,*,role,protected,replayable):
        if not _valid_id(source_id):
            raise SessionUnavailable("invalid_source")
        if role!="tool" or protected is not False or replayable is not True or type(raw) is not bytes:
            self._latest.pop(source_id,None)
            raise SessionUnavailable("not_explicitly_replayable_tool_evidence")
        sha=hashlib.sha256(raw).hexdigest()
        current=self._latest.get(source_id)
        if current is not None and current.sha256==sha and self._records[current].recall(sha)==raw:
            return current
        # A new observation supersedes current evidence even if it cannot be
        # captured safely. Never keep serving the older result as current.
        self._latest.pop(source_id,None)
        if len(self._records)>=self._max_sources or self._bytes+len(raw)>self._max_bytes:
            raise SessionUnavailable("source_capacity_requires_original_fallback")
        try:v=EvidenceView(source_id,raw)
        except ViewUnavailable as e:raise SessionUnavailable(str(e)) from None
        revision=self._revision.get(source_id,0)+1
        ref=SourceRef(self._id,source_id,revision,sha)
        self._records[ref]=v;self._latest[source_id]=ref;self._revision[source_id]=revision;self._bytes+=len(raw)
        return ref
    def _get(self,ref,allow_historical=False):
        if (type(ref) is not SourceRef or ref.session_id!=self._id or not _valid_id(ref.source_id) or type(ref.revision) is not int or type(ref.sha256) is not str or ref not in self._records):
            raise SessionUnavailable("unknown_or_cross_session_source")
        if allow_historical is not True and self._latest.get(ref.source_id)!=ref:
            raise SessionUnavailable("stale_source_requires_explicit_historical_recall")
        return self._records[ref]
    def recall(self,ref,*,allow_historical=False):
        return self._get(ref,allow_historical).recall(ref.sha256)
    def invalidate_views(self):
        # Trusted host calls this when instructions, approvals or task scope change.
        self._generation+=1
        self._issued.clear()
    def query(self,ref,queries):
        v=self._get(ref)
        if self._views>=self._max_views or self._view_bytes>=self._max_view_bytes:
            raise SessionUnavailable("query_budget_requires_original_fallback")
        try:view=v.query(queries,max_output_bytes=min(128*1024,self._max_view_bytes-self._view_bytes))
        except ViewUnavailable as e:raise SessionUnavailable(str(e)) from None
        receipt={"session_id":self._id,"generation":self._generation,"ref":asdict(ref),"view":view}
        size=len(_canonical(receipt))
        if size>self._max_view_bytes-self._view_bytes:
            raise SessionUnavailable("query_budget_requires_original_fallback")
        self._views+=1;self._view_bytes+=size
        self._issued.add(hashlib.sha256(_canonical(receipt)).hexdigest())
        return receipt
    def query_program(self,ref,steps):
        """Bounded declarative dependent queries; no code execution.

        A value_from binding is allowed only from the complete value of one
        unambiguous prior select, at an exact JSON pointer within that row.
        The caller receives nothing partial if any step fails.
        """
        from evidence_view import _at
        if type(steps) is not list or not 1<=len(steps)<=8:
            raise SessionUnavailable("invalid_program_steps")
        receipts=[]
        for step in steps:
            if type(step) is not dict:
                raise SessionUnavailable("invalid_program_step")
            q=copy.deepcopy(step)
            if q.get("op")=="select":
                predicates=q.get("where")
                if type(predicates) is not list:raise SessionUnavailable("invalid_program_predicates")
                for predicate in predicates:
                    if type(predicate) is not dict:raise SessionUnavailable("invalid_program_predicate")
                    if "value_from" not in predicate:continue
                    if set(predicate)!={"path","op","value_from"}:
                        raise SessionUnavailable("invalid_program_binding")
                    binding=predicate.pop("value_from")
                    if type(binding) is not dict or set(binding)!={"step","path"}:
                        raise SessionUnavailable("invalid_program_binding")
                    index=binding["step"]
                    if type(index) is not int or not 0<=index<len(receipts):
                        raise SessionUnavailable("binding_requires_prior_step")
                    prior=receipts[index]["view"]["results"][0]
                    if prior.get("op")!="select" or prior.get("matched_count")!=1:
                        raise SessionUnavailable("binding_requires_one_exact_match")
                    try:predicate["value"]=_at(prior["matches"][0]["value"],binding["path"])
                    except ViewUnavailable as e:raise SessionUnavailable(str(e)) from None
            receipts.append(self.query(ref,[q]))
        return receipts
    def verify(self,receipt):
        try:
            if type(receipt) is not dict or set(receipt)!={"session_id","generation","ref","view"}:
                return False
            if receipt["session_id"]!=self._id or type(receipt["generation"]) is not int or receipt["generation"]!=self._generation:
                return False
            if hashlib.sha256(_canonical(receipt)).hexdigest() not in self._issued:return False
            ref=SourceRef(**receipt["ref"])
            return self._get(ref).verify(receipt["view"])
        except (ValueError,TypeError,KeyError,AttributeError,RecursionError):
            return False
    def plan(self,original,proposed,receipts,count_exact=None,*,validated_profile=False,extra_tokens=0):
        """Only accept an exact scoped replacement of a registered tool observation.

        This is normalized JSON, not a provider-specific transport. For unknown
        host wire accounting or unvalidated task quality, return original.
        """
        unchanged=copy.deepcopy(original)
        fallback={"request":unchanged,"accepted":False,"reason":"unvalidated_or_unsafe","tokens_saved":None}
        if validated_profile is not True or count_exact is None or type(extra_tokens) is not int or extra_tokens<0:
            return fallback
        try:
            if type(original) is not dict or type(proposed) is not dict:
                return fallback
            a=original.get("messages");b=proposed.get("messages")
            if type(a) is not list or type(b) is not list or len(a)!=len(b):
                return fallback
            if not _equal({k:v for k,v in original.items() if k!="messages"},{k:v for k,v in proposed.items() if k!="messages"}):
                return fallback
            if type(receipts) is not list or not receipts or len(receipts)>len(a):
                return fallback
            by_id={}
            for r in receipts:
                if not self.verify(r):return fallback
                ref=SourceRef(**r["ref"])
                if ref.source_id in by_id:return fallback
                by_id[ref.source_id]=(ref,r)
            used=set();ids=set();calls=set()
            for old,new in zip(a,b):
                if type(old) is not dict or type(new) is not dict:return fallback
                i=old.get("id")
                if not _valid_id(i) or i in ids:return fallback
                ids.add(i)
                if old.get("role")=="tool":
                    call=old.get("tool_call_id")
                    if not _valid_id(call) or call in calls:return fallback
                    calls.add(call)
                if _equal(old,new):continue
                if (old.get("role")!="tool" or old.get("protected") is not False or
                    set(old)!={"id","role","tool_call_id","source","protected","content"} or
                    i not in by_id or type(old["content"]) is not str):
                    return fallback
                ref,r=by_id[i]
                if old["content"].encode()!=self.recall(ref):return fallback
                expected=copy.deepcopy(old);expected["content"]=_canonical(r).decode()
                if not _equal(new,expected):return fallback
                used.add(i)
            if used!=set(by_id):return fallback
            base=count_exact(copy.deepcopy(original));candidate=count_exact(copy.deepcopy(proposed))
            if type(base) is not int or type(candidate) is not int or min(base,candidate)<0 or candidate+extra_tokens>=base:
                return fallback
            return {"request":copy.deepcopy(proposed),"accepted":True,"reason":"host_counter_and_scope_verified",
                    "baseline_tokens":base,"emitted_tokens":candidate,"prior_extra_tokens":extra_tokens,
                    "tokens_saved":base-candidate-extra_tokens,"semantic_quality_verified":False}
        except Exception:
            # Host-provided counter may fail. No exception/payload data leak.
            return fallback

"""Opt-in local tool disclosure session. No tools are invoked.

The host must supply current authoritative tool metadata and refresh on scope,
permission, or provider tool-list changes. A receipt is not authorization to
call a tool, and cannot itself establish model-visible schema or provider savings.
"""
from __future__ import annotations
import copy
import hashlib
import json
import re
import secrets
from dataclasses import dataclass

_NAME=re.compile(r"[A-Za-z0-9_.:-]{1,128}\Z")
_SCOPE=re.compile(r"[A-Za-z0-9_.:-]{1,128}\Z")
MAX_TOOLS=10000
MAX_BYTES=16*1024*1024

def _canonical(value):
    return json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(",",":"),allow_nan=False).encode("utf-8")

def _digest(value):
    return hashlib.sha256(_canonical(value)).hexdigest()

class ToolDisclosureUnavailable(ValueError):pass

@dataclass(frozen=True)
class CatalogRef:
    session_id:str
    scope:str
    provider_revision:str
    generation:int
    sha256:str

class ToolDisclosureSession:
    def __init__(self):
        self._id=secrets.token_hex(16)
        self._generation=0
        self._current=None
        self._tools={}
        self._ordered=[]
        self._issued={}

    def invalidate(self):
        self._generation+=1
        self._current=None
        self._tools={}
        self._ordered=[]
        self._issued={}

    def refresh(self,scope,provider_revision,tools,*,authoritative):
        """Replace current authorization snapshot, never retain a stale fallback.

        The explicit host flag means host-confirmed, not model-provided consent.
        A successful identical refresh retains the existing reference. Any failure
        invalidates previous refs; new scopes/versions/metadata invalidate receipts.
        """
        old=self._current
        old_issued=self._issued
        self.invalidate()
        try:
            if (authoritative is not True or type(scope) is not str or not _SCOPE.fullmatch(scope)
                or type(provider_revision) is not str or not _SCOPE.fullmatch(provider_revision)
                or type(tools) is not list or len(tools)>MAX_TOOLS):
                raise ToolDisclosureUnavailable("unverified_catalog_or_bounds")
            byname={}
            for t in tools:
                if type(t) is not dict or type(t.get("name")) is not str or not _NAME.fullmatch(t["name"]) or type(t.get("inputSchema")) is not dict or t["name"] in byname:
                    raise ToolDisclosureUnavailable("invalid_schema_or_duplicate_name")
                byname[t["name"]]=t
            # Normalize object keys and list ordering only for identity; original
            # host schema values stay intact. Tool list ordering is not authority.
            ordered=sorted(byname.values(),key=lambda v:v["name"])
            raw=_canonical(ordered)
            if len(raw)>MAX_BYTES:raise ToolDisclosureUnavailable("catalog_size")
            sha=hashlib.sha256(raw).hexdigest()
            frozen=json.loads(raw)
            if old is not None and old.scope==scope and old.provider_revision==provider_revision and old.sha256==sha:
                self._current=old
                self._generation=old.generation
                self._issued=old_issued
            else:
                self._current=CatalogRef(self._id,scope,provider_revision,self._generation,sha)
            self._ordered=frozen
            self._tools={t["name"]:t for t in frozen}
            return self._current
        except (ValueError,TypeError,OverflowError,RecursionError) as e:
            # Never disclose private exception or metadata contents.
            if isinstance(e,ToolDisclosureUnavailable):raise
            raise ToolDisclosureUnavailable("invalid_catalog") from None

    def _check(self,ref):
        if type(ref) is not CatalogRef or self._current is None or ref!=self._current:
            raise ToolDisclosureUnavailable("stale_or_cross_scope_catalog")

    def get(self,ref,exact_name):
        self._check(ref)
        if type(exact_name) is not str or exact_name not in self._tools:
            raise ToolDisclosureUnavailable("not_current_authorized_tool")
        return copy.deepcopy(self._tools[exact_name])

    def search(self,ref,executable,query,*,offset=0,limit=5,ranked=False):
        """Use existing bounded CLI with the host's current catalog only."""
        from context_optimizer import _invoke
        self._check(ref)
        if (type(query) is not str or len(query.encode("utf-8"))>1024 or type(offset) is not int
            or offset<0 or type(limit) is not int or not 1<=limit<=50 or type(ranked) is not bool):
            raise ToolDisclosureUnavailable("invalid_search")
        try:
            response=_invoke(executable,"discover-ranked" if ranked else "discover",
                {"tools":self._ordered,"query":query,"offset":offset,"limit":limit})
            base={"results","total_matches","authorized_catalog_size","next_offset","can_list_all"}
            extra={"ranking","scope"}
            if (type(response) is not dict or (set(response)!=base and not (ranked and set(response)==base|extra))):
                raise ToolDisclosureUnavailable("invalid_discovery_result")
            if set(response)==base|extra and (response["ranking"]!="name_idf_action_alias_v1" or response["scope"]!="Lexical ranking hints only; not an authorization, semantic guarantee or invocation."):
                raise ToolDisclosureUnavailable("invalid_discovery_result")
            results=response["results"];total=response["total_matches"];size=response["authorized_catalog_size"];nxt=response["next_offset"]
            if (type(total) is not int or not 0<=total<=len(self._tools) or type(size) is not int or size!=len(self._tools)
                or response["can_list_all"] is not True or type(results) is not list or len(results)!=min(limit,max(0,total-offset))):
                raise ToolDisclosureUnavailable("invalid_discovery_result")
            expected_next=offset+len(results) if results and offset+len(results)<total else None
            if nxt!=expected_next or (nxt is not None and type(nxt) is not int):
                raise ToolDisclosureUnavailable("invalid_discovery_result")
            names=[]
            for item in results:
                if (type(item) is not dict or set(item)!={"name","description_preview"} or type(item["name"]) is not str or item["name"] not in self._tools):
                    raise ToolDisclosureUnavailable("invalid_discovery_result")
                name=item["name"];description=self._tools[name].get("description")
                preview=description[:160] if type(description) is str else ""
                if type(item["description_preview"]) is not str or item["description_preview"]!=preview or name in names:
                    raise ToolDisclosureUnavailable("invalid_discovery_result")
                names.append(name)
            # Empty query (including punctuation-only) must enumerate the exact
            # current host catalog, regardless of helper-supplied pagination.
            if not any(ch.isalnum() for ch in query):
                if total!=len(self._tools) or names!=sorted(self._tools)[offset:offset+limit]:
                    raise ToolDisclosureUnavailable("invalid_discovery_result")
            self._check(ref)
            return response
        except ToolDisclosureUnavailable:raise
        except Exception:raise ToolDisclosureUnavailable("discovery_unavailable") from None

    def schema_receipt(self,ref,exact_name):
        tool=self.get(ref,exact_name)
        if exact_name not in self._issued:
            self._issued[exact_name]={"session_id":ref.session_id,"scope":ref.scope,"provider_revision":ref.provider_revision,
                "generation":ref.generation,"catalog_sha256":ref.sha256,"name":exact_name,"schema_sha256":_digest(tool),
                "receipt_id":secrets.token_hex(16)}
        return copy.deepcopy(self._issued[exact_name])

    def can_reuse(self,ref,receipt,*,visible_schema,host_verified):
        """Detect possible disclosure reuse; no omission or payload rewrite here.

        The host must provide the exact schema still present in the current model
        context (not a model claim). Caller separately checks actual provider wire
        format, trusted request token count, quality gates and tool authorization.
        """
        if host_verified is not True or type(receipt) is not dict or type(visible_schema) is not dict:
            return False
        try:
            name=receipt["name"]
            return (receipt==self._issued.get(name)
                and _canonical(visible_schema)==_canonical(self.get(ref,name)))
        except (ToolDisclosureUnavailable,KeyError,ValueError,TypeError,OverflowError,RecursionError):
            return False
    def validate_dispatch(self,ref,receipt,*,host_authoritative,available_verified):
        """Return current exact metadata only after separate host availability check.

        This does not invoke, grant permissions, or prove current reachability
        beyond the caller's fresh check. The host rechecks authorization at dispatch.
        A listed tool can be unavailable, and stale/revoked receipts are never reused.
        """
        if host_authoritative is not True or available_verified is not True or type(receipt) is not dict:
            raise ToolDisclosureUnavailable("dispatch_not_confirmed_by_host")
        try:
            name=receipt["name"]
            self._check(ref)
            if receipt!=self._issued.get(name):
                raise ToolDisclosureUnavailable("stale_or_mismatched_schema_receipt")
            return self.get(ref,name)
        except (ValueError,TypeError,KeyError) as e:
            if isinstance(e,ToolDisclosureUnavailable):raise
            raise ToolDisclosureUnavailable("invalid_dispatch_receipt") from None

"""Experimental Graphify structural query adapter.

The host supplies an authorized project root and expected index digest.
Graph relationships (particularly inferred edges) are not proof of runtime
behavior. Source bytes are verified against the indexed snapshot. Ambiguity,
staleness, bad paths and bounded-output violations fail closed; no automatic
source filtering or external execution.
"""
from __future__ import annotations
import hashlib
import re
import stat
from pathlib import Path, PurePosixPath
from collections import defaultdict
from table_projection import parse

MAX_INDEX=4*1024*1024
MAX_SOURCES=4096
MAX_SYMBOLS=100_000
MAX_EDGES=500_000
MAX_SOURCE=4*1024*1024
MAX_TOTAL=128*1024*1024
MAX_RESULTS=128
MAX_LINES=400
MAX_SLICE=64*1024
_DIGEST=re.compile(r"[a-f0-9]{64}\Z")

class GraphUnavailable(ValueError):
    """Use an explicit source search/fresh snapshot instead of guessing."""

def _sha(raw):return hashlib.sha256(raw).hexdigest()

def _valid_rel(rel):
    if type(rel) is not str or not rel or len(rel)>512 or "\\" in rel or ":" in rel:
        return False
    if any(p in ("",".","..") for p in rel.split("/")):
        return False
    return not PurePosixPath(rel).is_absolute()

def _inspect_reparse(path):
    info=path.lstat()
    if stat.S_ISLNK(info.st_mode) or getattr(info,"st_file_attributes",0)&getattr(stat,"FILE_ATTRIBUTE_REPARSE_POINT",0):
        raise GraphUnavailable("reparse_or_symlink_source")
    return info

def _normalize(label):
    # Normalize parser display decorations only; never case-fold exact identifiers.
    return label.removeprefix(".").removesuffix("()")

def _lines(raw):
    try:
        raw.decode("utf-8")
    except UnicodeError:raise GraphUnavailable("unsupported_source_encoding") from None
    if b"\r" in raw.replace(b"\r\n",b""):
        raise GraphUnavailable("unsupported_line_endings")
    lines=raw.split(b"\n")
    return [part+b"\n" for part in lines[:-1]]+([lines[-1]] if lines[-1] else [])

class GraphContext:
    def __init__(self,root,index_raw,index_sha256,*,immutable_snapshot=False):
        if (type(index_raw) is not bytes or len(index_raw)>MAX_INDEX or
                type(index_sha256) is not str or _sha(index_raw)!=index_sha256):
            raise GraphUnavailable("index_identity_mismatch")
        self._root=Path(root).resolve(strict=True)
        if not self._root.is_dir():raise GraphUnavailable("invalid_root")
        if type(immutable_snapshot) is not bool:raise GraphUnavailable("invalid_snapshot_authority")
        self._immutable_snapshot=immutable_snapshot
        self.index_sha256=index_sha256
        try:data=parse(index_raw.decode("utf-8"))
        except (ValueError,UnicodeError,TypeError,RecursionError):
            raise GraphUnavailable("unsupported_index") from None
        if type(data) is not dict or set(data)!={"schema","engine","version","sources","symbols","edges"}:
            raise GraphUnavailable("unknown_index_schema")
        if data["engine"]!="graphifyy" or type(data["schema"]) is not int or data["schema"]!=1 or type(data["version"]) is not str:
            raise GraphUnavailable("unknown_graph_engine")
        sources,symbols,edges=data["sources"],data["symbols"],data["edges"]
        if (type(sources) is not dict or not 1<=len(sources)<=MAX_SOURCES or
            type(symbols) is not list or len(symbols)>MAX_SYMBOLS or
            type(edges) is not list or len(edges)>MAX_EDGES):
            raise GraphUnavailable("index_bounds")
        self._sources=sources
        for path,digest in sources.items():
            if not _valid_rel(path) or type(digest) is not str or not _DIGEST.fullmatch(digest):
                raise GraphUnavailable("invalid_source_manifest")
        self._symbols=symbols;self._edges=edges
        self._adj=defaultdict(list)
        for i,s in enumerate(symbols):
            if (type(s) is not dict or set(s)!={"label","file","line"} or type(s["label"]) is not str or
                not s["label"] or len(s["label"])>512 or type(s["file"]) is not str or s["file"] not in sources or
                type(s["line"]) is not int or s["line"]<1):
                raise GraphUnavailable("invalid_symbol")
        for e in edges:
            if (type(e) is not list or len(e)!=4 or type(e[0]) is not int or type(e[1]) is not int or
                not 0<=e[0]<len(symbols) or not 0<=e[1]<len(symbols) or
                type(e[2]) is not str or not e[2] or len(e[2])>64 or e[3] not in ("EXTRACTED","INFERRED")):
                raise GraphUnavailable("invalid_edge")
            self._adj[e[0]].append(e)
            if e[1]!=e[0]:self._adj[e[1]].append(e)
        self.verify_all()

    def _path(self,rel):
        if not _valid_rel(rel) or rel not in self._sources:
            raise GraphUnavailable("source_not_in_verified_manifest")
        path=self._root
        try:
            for part in rel.split("/"):
                path=path/part
                _inspect_reparse(path)
            resolved=path.resolve(strict=True)
            if not resolved.is_relative_to(self._root):
                raise GraphUnavailable("source_escapes_root")
            info=resolved.stat()
            if not stat.S_ISREG(info.st_mode) or info.st_size>MAX_SOURCE:
                raise GraphUnavailable("source_size_or_type")
            return resolved
        except (OSError,ValueError) as e:
            if isinstance(e,GraphUnavailable):raise
            raise GraphUnavailable("source_unavailable") from None

    def recall(self,rel):
        try:
            path=self._path(rel)
            with path.open("rb") as f:raw=f.read(MAX_SOURCE+1)
        except OSError:raise GraphUnavailable("source_unavailable") from None
        if len(raw)>MAX_SOURCE or _sha(raw)!=self._sources[rel]:
            raise GraphUnavailable("stale_source_hash")
        return raw

    def verify_all(self):
        total=0;counts={}
        for rel in self._sources:
            raw=self.recall(rel);total+=len(raw)
            if total>MAX_TOTAL:raise GraphUnavailable("source_budget")
            counts[rel]=len(_lines(raw))
        for s in self._symbols:
            if s["line"]>max(1,counts[s["file"]]):
                raise GraphUnavailable("invalid_symbol_anchor")
        return {"index_sha256":self.index_sha256,"verified_source_count":len(counts),
                "source_bytes":total,"symbols":len(self._symbols),"edges":len(self._edges)}

    def find(self,label,*,mode="exact",file=None,limit=40):
        if type(label) is not str or not label or len(label)>512 or mode not in ("exact","contains") or type(limit) is not int or not 1<=limit<=MAX_RESULTS:
            raise GraphUnavailable("invalid_query")
        if file is not None and (not _valid_rel(file) or file not in self._sources):
            raise GraphUnavailable("invalid_file_filter")
        if not self._immutable_snapshot:self.verify_all()
        out=[]
        for i,s in enumerate(self._symbols):
            if file is not None and file!=s["file"]:continue
            match=(_normalize(label)==_normalize(s["label"])) if mode=="exact" else label.casefold() in s["label"].casefold()
            if match:
                if len(out)>=limit:raise GraphUnavailable("ambiguous_result_requires_refinement")
                # Reverify matched source before using a location.
                self.recall(s["file"])
                out.append({"id":i,**s})
        return out

    def audit_rust_definitions(self,identifier,*,file=None,limit=40):
        """Discover overlooked Rust declaration candidates; not a semantic parser.

        Search every authorized Rust source (or the explicit exact file), including
        repeated cfg declarations and line-broken signatures. Comments, strings,
        macros and inactive cfg branches may produce candidates: callers must inspect
        exact source. No statement of graph or program completeness is implied.
        """
        if (type(identifier) is not str or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*",identifier)
            or type(limit) is not int or not 1<=limit<=MAX_RESULTS):
            raise GraphUnavailable("invalid_rust_identifier_or_limit")
        if file is not None and (not _valid_rel(file) or file not in self._sources or not file.endswith(".rs")):
            raise GraphUnavailable("invalid_rust_file_filter")
        matches=self.find(identifier,file=file,limit=limit)
        pattern=re.compile(r"\b(?:fn|struct|enum|union|trait|type|mod|const|static)\s+(?:r#)?"
                           +re.escape(identifier)+r"(?![\w#])")
        files=[file] if file is not None else sorted(f for f in self._sources if f.endswith(".rs"))
        candidates=[]
        for rel in files:
            raw=self.recall(rel)
            source=raw.decode("utf-8")
            # Calculate line anchors with a single monotonic scan, preserve exact bytes for later reads.
            prior=0;line=1
            for hit in pattern.finditer(source):
                line+=source.count("\n",prior,hit.start());prior=hit.start()
                related=[m["id"] for m in matches if m["file"]==rel and m["line"]==line]
                if len(candidates)>=limit:
                    raise GraphUnavailable("lexical_candidate_limit_requires_refinement")
                candidates.append({"file":rel,"line":line,"graph_ids":related,
                                   "provenance":"LEXICAL_CANDIDATE_NOT_PARSED"})
        unmatched=[c for c in candidates if not c["graph_ids"]]
        return {"identifier":identifier,"index_sha256":self.index_sha256,
                "verified_rust_files":len(files),"graph_matches":matches,
                "source_candidates":candidates,
                "unrepresented_candidates":unmatched,
                "scope":"Exact lexical Rust declaration candidates; inspect source for cfg, macros and comments; graph and lexical results may both be incomplete."}

    def neighbors(self,symbol_id,*,direction="both",relation=None,provenance=None,limit=48):
        if (type(symbol_id) is not int or not 0<=symbol_id<len(self._symbols) or
            direction not in ("both","in","out") or (relation is not None and type(relation) is not str) or
            provenance not in (None,"EXTRACTED","INFERRED") or type(limit) is not int or not 1<=limit<=MAX_RESULTS):
            raise GraphUnavailable("invalid_neighbor_query")
        if not self._immutable_snapshot:self.verify_all()
        self.recall(self._symbols[symbol_id]["file"]);out=[]
        for a,b,r,p in self._adj[symbol_id]:
            if direction=="out" and a!=symbol_id or direction=="in" and b!=symbol_id:continue
            if relation is not None and relation!=r or provenance is not None and provenance!=p:continue
            if len(out)>=limit:raise GraphUnavailable("neighbor_limit_requires_refinement")
            other=b if a==symbol_id else a;s=self._symbols[other]
            self.recall(s["file"])
            out.append({"id":other,**s,"relation":r,"provenance":p,"direction":"out" if a==symbol_id else "in"})
        return out

    def read_lines(self,rel,first,last):
        if type(first) is not int or type(last) is not int or not 1<=first<=last or last-first+1>MAX_LINES:
            raise GraphUnavailable("invalid_line_range")
        raw=self.recall(rel);lines=_lines(raw)
        if last>len(lines):raise GraphUnavailable("line_range_out_of_bounds")
        part=b"".join(lines[first-1:last])
        if len(part)>MAX_SLICE:raise GraphUnavailable("slice_limit")
        return {"file":rel,"source_sha256":self._sources[rel],"first":first,"last":last,
                "text":part.decode("utf-8"),"index_sha256":self.index_sha256,
                "scope":"exact source slice; graph edges are structural, not runtime proof"}

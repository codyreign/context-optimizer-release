"""Exact artifact identity and availability, distinct from finding a description.

Host supplies authorized immutable byte evidence and verified message references.
No filesystem, network, automatic delivery, inferred lineage, or semantic search.
"""
from __future__ import annotations
import hashlib,json,re,copy
_ID=re.compile(r'[A-Za-z0-9_.:-]{1,128}\Z')
_SHA=re.compile(r'[a-f0-9]{64}\Z')
_MAX_TOTAL=32*1024*1024
class ArtifactUnavailable(ValueError):pass

def _id(x):return type(x) is str and _ID.fullmatch(x) is not None
def _sha(x):return hashlib.sha256(x).hexdigest()
def _canon(x):return json.dumps(x,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
class ArtifactLedger:
    def __init__(self,scope,artifacts,messages,*,authorized):
        if authorized is not True or not _id(scope) or type(artifacts) is not list or type(messages) is not list or not 1<=len(artifacts)<=128 or len(messages)>2048:raise ArtifactUnavailable('unverified_artifact_scope')
        self._scope=scope;self._items={};self._families={};self._messages=[];total=0
        for a in artifacts:
            if type(a) is not dict or set(a)!={'id','family','revision','sha256','bytes'} or not _id(a['id']) or not _id(a['family']) or type(a['revision']) is not int or not 1<=a['revision']<=100000 or type(a['sha256']) is not str or not _SHA.fullmatch(a['sha256']) or a['id'] in self._items:raise ArtifactUnavailable('invalid_artifact_record')
            data=a['bytes'];family=self._families.setdefault(a['family'],{})
            if a['revision'] in family:raise ArtifactUnavailable('ambiguous_revision')
            if data is not None:
                if type(data) is not bytes or len(data)>_MAX_TOTAL or _sha(data)!=a['sha256']:raise ArtifactUnavailable('artifact_digest_mismatch')
                total+=len(data)
                if total>_MAX_TOTAL:raise ArtifactUnavailable('artifact_capacity')
            self._items[a['id']]=dict(a);family[a['revision']]=a['id']
        m_ids=set();text_bytes=0
        for m in messages:
            if type(m) is not dict or set(m)!={'id','text','artifact_refs'} or not _id(m['id']) or m['id'] in m_ids or type(m['text']) is not str or type(m['artifact_refs']) is not list or len(m['artifact_refs'])>16 or any(not _id(x) or x not in self._items for x in m['artifact_refs']) or len(set(m['artifact_refs']))!=len(m['artifact_refs']):raise ArtifactUnavailable('invalid_message_reference')
            try:text_bytes+=len(m['text'].encode())
            except UnicodeError:raise ArtifactUnavailable('invalid_message_encoding') from None
            if text_bytes>2*1024*1024:raise ArtifactUnavailable('message_capacity')
            m_ids.add(m['id']);self._messages.append(copy.deepcopy(m))
        manifest={'scope':scope,'items':[self._meta(a) for a in sorted(self._items.values(),key=lambda x:x['id'])],'messages':self._messages}
        self._manifest=_sha(_canon(manifest))
    def _meta(self,a):return {'id':a['id'],'family':a['family'],'revision':a['revision'],'sha256':a['sha256'],'availability':'verified_local_bytes' if a['bytes'] is not None else 'reference_only','bytes':len(a['bytes']) if a['bytes'] is not None else None}
    def search(self,phrase,*,limit=10):
        if type(phrase) is not str or not 1<=len(phrase)<=256 or type(limit) is not int or not 1<=limit<=50:raise ArtifactUnavailable('invalid_search')
        q=phrase.casefold();hits=[{'message_id':m['id'],'text':m['text'],'artifact_refs':[self._meta(self._items[x]) for x in m['artifact_refs']]} for m in self._messages if q in m['text'].casefold()]
        result={'manifest_sha256':self._manifest,'scope':self._scope,'query':phrase,'hit_count':len(hits),'results':hits[:limit],'truncated':len(hits)>limit,'notice':'Literal matches and host-verified references only; no inferred artifact choice.'}
        if len(_canon(result))>128*1024:raise ArtifactUnavailable('narrow_artifact_search_required')
        return result
    def resolve(self,artifact_id,selection='exact'):
        if not _id(artifact_id) or artifact_id not in self._items or type(selection) is not str or selection not in ('exact','original','latest'):raise ArtifactUnavailable('unknown_artifact_or_selection')
        a=self._items[artifact_id];family=self._families[a['family']]
        if selection=='original':
            # Host must register revision 1 to establish an original; no guess.
            if 1 not in family:raise ArtifactUnavailable('original_not_indexed')
            a=self._items[family[1]]
        elif selection=='latest':a=self._items[family[max(family)]]
        return {'manifest_sha256':self._manifest,'scope':self._scope,'anchor_id':artifact_id,'selection':selection,'artifact':self._meta(a),'notice':'Resolved identifier is not delivery; latest means latest indexed in this manifest, not guaranteed current. Exact bytes require separate availability and authorization.'}
    def recall(self,receipt):
        if type(receipt) is not dict:raise ArtifactUnavailable('invalid_artifact_receipt')
        try:expected=self.resolve(receipt['anchor_id'],receipt['selection'])
        except (KeyError,ArtifactUnavailable):raise ArtifactUnavailable('invalid_artifact_receipt') from None
        if _canon(receipt)!=_canon(expected):raise ArtifactUnavailable('stale_or_mismatched_receipt')
        a=self._items[expected['artifact']['id']]
        if a['bytes'] is None:raise ArtifactUnavailable('reference_found_original_bytes_unavailable')
        if _sha(a['bytes'])!=a['sha256']:raise ArtifactUnavailable('artifact_digest_mismatch')
        return a['bytes']

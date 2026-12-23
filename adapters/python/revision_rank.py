"""Bounded lexical line ranking. Ranking is a hint, never a completeness proof."""
from collections import Counter
import math,re
from text_evidence import TextEvidenceUnavailable
_STOP=frozenset('a an and are as at be been but by can could did do does for from had has have how i in is it its me my of on or our should so than that the their them then there these they this to up was were what when where which who why will with would you your'.split())
_WORD=re.compile(r"[^\W_]+",re.UNICODE)
def words(text):return [w for w in _WORD.findall(text.casefold()) if w not in _STOP]

def rank_lines(lines,query,limit=3):
    """Input ordered (version, 1-based line, exact text); positive BM25 scores only."""
    if (type(query) is not str or not query or len(query)>1024 or type(limit) is not int or not 1<=limit<=16):
        raise TextEvidenceUnavailable('invalid_rank_query')
    try:
        if len(query.encode("utf-8"))>1024:raise TextEvidenceUnavailable("invalid_rank_query")
    except UnicodeError:raise TextEvidenceUnavailable("invalid_rank_query") from None
    terms=tuple(sorted(set(words(query))))
    if not terms or len(terms)>64:raise TextEvidenceUnavailable('invalid_rank_terms')
    if len(lines)>10000:raise TextEvidenceUnavailable('rank_line_limit_requires_scope')
    indexed=[];freq=Counter();total=0;required=set(terms)
    for rev,i,line in lines:
        tokens=words(line)
        if not tokens:continue
        matches=Counter(w for w in tokens if w in required)
        freq.update(matches.keys());total+=len(tokens);indexed.append((rev,i,line,len(tokens),matches))
    n=len(indexed)
    if not n:return []
    avg=total/n;k1=1.2;b=0.75
    idf={w:math.log1p((n-freq[w]+0.5)/(freq[w]+0.5)) for w in terms}
    scored=[]
    for rev,i,line,length,m in indexed:
        if not m:continue
        norm=k1*(1-b+b*length/avg)
        score=sum(idf[w]*m[w]*(k1+1)/(m[w]+norm) for w in terms if w in m)
        scored.append((score,rev,i,line))
    scored.sort(key=lambda x:(-x[0],x[1],x[2]))
    return [{'revision':rev,'line':i,'text':line} for score,rev,i,line in scored[:limit]]

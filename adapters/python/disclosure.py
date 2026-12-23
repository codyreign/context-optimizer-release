"""Opt-in plain-language account of what was seen, recoverable, and measured.

No automatic context modification or tool dispatch. Only verified host observations
can establish actual input use and recoverability; local estimates stay separate.
"""
from __future__ import annotations
import json
UNITS={'provider_input_tokens':'Measured provider input tokens','local_serialized_tokens':'Local serialized text tokens','png_bytes':'PNG bytes','pixels':'Image pixels'}
PARTS={'answer','planning','retrieval','retries','restoration'}
class DisclosureUnavailable(ValueError):pass

def _count(x):return type(x) is int and 0<=x<=10**12
def _label(v,maxlen=160):return type(v) is str and 1<=len(v)<=maxlen and not any(ord(c)<32 for c in v)

def make_card(evidence,measurement,checks):
    if type(evidence) is not list or len(evidence)>16 or type(measurement) is not dict or type(checks) is not dict:raise DisclosureUnavailable('invalid_disclosure')
    source_rows=[];names=set()
    for e in evidence:
        if type(e) is not dict or set(e)!={'label','sent','recovery','restore_action'} or not _label(e['label']) or e['label'] in names or e['sent'] not in ('full','excerpt','not_sent') or e['recovery'] not in ('verified_available','unavailable','unverified') or (e['restore_action'] is not None and not _label(e['restore_action'])):raise DisclosureUnavailable('invalid_evidence_row')
        if e['recovery']!='verified_available' and e['restore_action'] is not None:raise DisclosureUnavailable('unverified_restore_action')
        names.add(e['label']);source_rows.append(dict(e))
    unit=measurement.get('unit');baseline=measurement.get('baseline');parts=measurement.get('candidate_parts')
    if unit is not None and unit not in UNITS:raise DisclosureUnavailable('invalid_measurement_unit')
    measured=measurement.get('matched') is True and measurement.get('complete') is True and measurement.get('verified') is True
    if measured:
        if unit is None or not _count(baseline) or type(parts) is not dict or set(parts)!=PARTS or not all(_count(v) for v in parts.values()):raise DisclosureUnavailable('invalid_complete_measurement')
        total=sum(parts.values());saved=baseline-total;pct=round(100*saved/baseline,2) if baseline else None
        cost={'unit':unit,'unit_label':UNITS[unit],'baseline':baseline,'candidate_parts':dict(parts),'candidate_total':total,'saved':saved,'savings_pct':pct,'status':'matched_observed','scope':'Not a universal prediction or subscription/billing estimate.'}
    else:cost={'unit':unit,'unit_label':UNITS.get(unit,'Not measured'),'baseline':None,'candidate_total':None,'saved':None,'savings_pct':None,'status':'not_measured','scope':'No complete verified matched measurement; no savings claim.'}
    if set(checks)!={'tasks','baseline_passed','candidate_passed','scope','remaining'} or not _count(checks['tasks']) or checks['tasks']<1 or any(not _count(checks[k]) or checks[k]>checks['tasks'] for k in ('baseline_passed','candidate_passed')) or not _label(checks['scope'],280) or not _label(checks['remaining'],280):raise DisclosureUnavailable('invalid_acceptance_counts')
    return {'evidence':source_rows,'measurement':cost,'checks':dict(checks),'notice':'What was sent is separate from what can be restored. A recorded pass does not guarantee future quality.'}

def render(card):
    lines=['What the model saw']
    for e in card['evidence']:
        line=f"- {e['label']}: {e['sent'].replace('_',' ')}; original {e['recovery'].replace('_',' ')}."
        if e['restore_action']:line+=' Restore: '+e['restore_action']+'.'
        lines.append(line)
    c=card['measurement'];lines.append('Measured cost')
    if c['status']=='not_measured':lines.append('Not measured; no verified matched savings.')
    else:
        pct=c['savings_pct'];change='not defined (zero baseline)' if pct is None else f'{abs(pct):.2f}% '+('less' if pct>=0 else 'more')
        lines.append(f"{c['unit_label']}: {c['baseline']:,} to {c['candidate_total']:,} ({change}).")
        p=c['candidate_parts'];lines.append('Candidate measured contributions (embedded data counted once): '+', '.join(f'{k} {p[k]:,}' for k in ('answer','planning','retrieval','retries','restoration'))+'.')
        lines.append(c['scope'])
    q=card['checks'];lines.extend(['Acceptance results',f"Baseline {q['baseline_passed']}/{q['tasks']}; candidate {q['candidate_passed']}/{q['tasks']}. {q['scope']}",f"Still unverified: {q['remaining']}",card['notice']]);return '\n'.join(lines)

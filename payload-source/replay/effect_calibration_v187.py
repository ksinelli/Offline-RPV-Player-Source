"""Refine ONLY a v186-approved correction using independent effect coordinates.
Exact historical timing is unknown. No correction is inferred from effects alone.
"""
from pathlib import Path
import copy,json
from calibration_v185 import prepare as prepare_start
from calibration_shadow_v185 import OFFSETS
from mid_calibration_v186 import analyze,write_copy
from repeated_landmark_audit import summarize
from effect_audit import audit as effect_audit
from effect_constraints import solve


def refine(case,decision,effects):
    def unchanged(reason):return dict(status='unchanged',reason=reason)
    cmds=case['movement_commands']; rows=[e for e in effects['rows'] if e['interval']==case['interval']]
    ctrl=effects['control_stats']['0']
    if effects['clock_anomalies'] or ctrl['total']<30 or ctrl['total']!=ctrl['exact']:return unchanged('Effect controls insufficient or inconsistent')
    if not rows:return unchanged('No player-linked effects in interval')
    indices={c['index']:c for c in cmds}
    def predicted(e):
        prior=[OFFSETS[c['direction']&7] for c in decision['insertions'] if c['index']<e['index']]
        return [sum(p[a] for p in prior) for a in (0,1)]
    before=sum(predicted(e)==e['residual'] for e in rows)
    if before==len(rows):return unchanged('v186 already agrees with effects')
    # Multiple mismatching ORIGINAL observations, not just a single effect.
    if len({e['t_ms'] for e in rows if any(e['residual'])})<2:return unchanged('Insufficient independent effect times')
    if len(cmds)>250:return unchanged('Bounded search exceeded')
    s=solve(case,rows,limit=2)
    if s['minimum']!=len(decision['insertions']) or len(s['solutions'])!=1:return unchanged('No unique equal-cost effect-constrained solution')
    selected=s['solutions'][0]
    if any(c['change']!='add' or c['direction']>7 or c['index'] not in indices or sum(k['t_ms']==c['t_ms'] for k in cmds)!=1 for c in selected):return unchanged('Unsupported edit or ambiguous same-time movement')
    return dict(status='apply',reason='Unique equal-cost insertion hypothesis agrees with all selected effects and spatial evidence',interval=case['interval'],effect_count=len(rows),v186_matches=before,proposed_matches=len(rows),insertions=[{k:c[k] for k in ('index','t_ms','direction')} for c in selected])


def verify_effects(before,after,targets):
    a,b=before['rows'],after['rows']
    if len(a)!=len(b):raise ValueError('Effect observation count changed')
    for x,y in zip(a,b):
        keys=('t_ms','interval','kind','op','art','recorded')
        if any(x[k]!=y[k] for k in keys):raise ValueError('Effect identity changed')
        if x['interval'] in targets:
            if y['residual']!=[0,0]:raise ValueError('Target effect mismatch')
        elif x['residual']!=y['residual']:raise ValueError('Non-target effect changed')
    return dict(total=len(b),matching=sum(e['residual']==[0,0] for e in b),target_observations=sum(e['interval'] in targets for e in b))


def prepare(source,session):
    source,session=Path(source),Path(session)
    base,start=prepare_start(source,session)
    effective=base; detail=[]; baseline=None
    try:
        baseline=analyze(base); mid=copy.deepcopy(baseline)
        if baseline['status']=='apply':
            try:
                effects=effect_audit(base); cases={c['interval']:c for c in summarize(base)['candidates']}
                for d in mid['decisions']:
                    if d['status']!='apply':continue
                    r=refine(cases[d['interval']],d,effects); detail.append(r)
                    if r['status']=='apply':d.update(insertions=r['insertions'],reason=r['reason'])
                targets={r['interval'] for r in detail if r['status']=='apply'}
                if targets:
                    mid['insertions']=[p for d in mid['decisions'] if d['status']=='apply' for p in d['insertions']]
                    dest=session/'effect-calibrated-input'/source.name
                    try:
                        effective=write_copy(base,dest,mid)
                        mid['effect_verification']=verify_effects(effects,effect_audit(effective),targets)
                    except Exception:
                        dest.unlink(missing_ok=True); effective=base; raise
                else:mid=copy.deepcopy(baseline)
            except Exception as exc:
                detail.append(dict(status='unchanged',reason='Refinement failed verification: '+str(exc)));mid=copy.deepcopy(baseline);effective=base
            if effective==base:
                effective=write_copy(base,session/'movement-calibrated-input'/source.name,mid)
        mid['effect_refinements']=detail
    except Exception as exc:
        effective=base;mid=dict(status='unchanged',reason='Movement calibration skipped: '+str(exc),insertions=[],effect_refinements=detail)
    (session/'movement_calibration_v187.json').write_text(json.dumps(mid,indent=2)+'\n',encoding='utf-8')
    return effective,start,mid

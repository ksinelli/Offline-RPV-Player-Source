"""Bounded research-only insertion/removal hypotheses. No playback changes."""
from itertools import combinations
from calibration_shadow_v185 import OFFSETS

def solve(case,effects,limit=2):
    cmds=case['movement_commands']; constraints=[(v['t_ms'],'xy'.index(v['axis']),v['offset']) for v in case['landmark_votes']+case['baseline_strips']]; choices=[]
    for c in cmds:
        dx,dy=OFFSETS[c['direction']&7];choices.append((c,dx,dy,'add'))
        if c['stepped']:choices.append((c,-dx,-dy,'remove'))
    for n in range(1,limit+1):
        sol=[]
        for pair in combinations(choices,n):
            if len({p[0]['index'] for p in pair})!=len(pair):continue
            if [sum(p[a] for p in pair) for a in (1,2)]!=list(case['end']['residual']):continue
            if not all(sum(p[a+1] for p in pair if p[0]['t_ms']<=t)==v for t,a,v in constraints):continue
            if not all([sum(p[a] for p in pair if p[0]['index']<v['index']) for a in (1,2)]==v['residual'] for v in effects):continue
            sol.append([dict(p[0],delta=[p[1],p[2]],change=p[3]) for p in pair])
        if sol:return dict(minimum=n,solutions=sol)
    return dict(minimum=None,solutions=[])

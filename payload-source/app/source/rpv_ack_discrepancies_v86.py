"""Minimum-exception diagnostic for acknowledged movement. No playback changes.
Each command may turn/stay or move in its recorded heading. A departure from
turn-first costs one. No inserted steps, heading swaps, relocations, or Z claims.
Exact effect XY observations can be used as conditional waypoints; never silently
replace a raw coordinate. Results are hypotheses, not historical proof.
"""
import argparse,bisect,collections,json
from pathlib import Path
from offline_rpv import DIRECTIONS
from rpv_movement_reconstruction_v71 import write

def solve(start,facing,commands,waypoints,max_cost=12,max_states=100000):
    """Forward minimal cost and backward viable layers, with exact XY waypoints
    after command counts 0..n. Count distinct minimum-cost action sequences.
    """
    start=tuple(start[:2]);n=len(commands);wp={int(i):tuple(q[:2]) for i,q in waypoints.items()}
    if any(not 0<=i<=n for i in wp):raise ValueError('invalid waypoint')
    if 0 in wp and wp[0]!=start:return dict(status='contradiction',at=0)
    layers=[{start:(0,1)}];back=[];f=facing&7
    future=sorted(wp.items());
    for i,c in enumerate(commands,1):
        d=c['direction']&7;dx,dy=DIRECTIONS[d];expected=d==f;f=d
        states={};parents=collections.defaultdict(set)
        target=wp.get(i);next_wp=next(((j,p) for j,p in future if j>=i),None)
        for q,(cost,count) in layers[-1].items():
            for move in (False,True):
                p=(q[0]+dx,q[1]+dy) if move else q;v=cost+(move!=expected)
                if v>max_cost or target is not None and p!=target:continue
                if next_wp and max(abs(p[a]-next_wp[1][a]) for a in (0,1))>next_wp[0]-i:continue
                prior=states.get(p)
                if prior is None or v<prior[0]:states[p]=(v,count);parents[p]={(q,move)}
                elif v==prior[0]:states[p]=(v,prior[1]+count);parents[p].add((q,move))
        if not states:return dict(status='no_path_under_model',at=i,max_cost=max_cost)
        if len(states)>max_states:return dict(status='budget_exceeded',at=i)
        layers.append(states);back.append(parents)
    cost=min(c for c,_ in layers[-1].values());viable={q for q,(c,_) in layers[-1].items() if c==cost};count=sum(layers[-1][q][1] for q in viable);positions=[];actions=[]
    for parents in reversed(back):
        positions.append(sorted(viable));trans={x for q in viable for x in parents[q]};actions.append(sorted({m for _,m in trans}));viable={p for p,_ in trans}
    assert viable=={start}
    return dict(status='conditional',min_exceptions=cost,path_count=count,positions=list(reversed(positions)),move_options=list(reversed(actions)))

def checkpoints(commands,checks,end):
    ids=[c['index'] for c in commands];wp={len(ids):tuple(end[:2])};conflicts=[]
    for e in checks:
        k=bisect.bisect_left(ids,e['index']);p=tuple(e['xyz'][:2]);old=wp.get(k)
        if old is not None and old!=p:conflicts.append(dict(command_count=k,old=old,new=p,effect_index=e['index']))
        else:wp[k]=p
    return wp,conflicts

def gap_audit(start,commands,waypoints):
    """Optimistic reachability without any turn-cost bound or collision rule.
    Minimum XY distance from the attainable endpoint to the observed target is
    a lower bound on unrepresented displacement, not a proposed missing step.
    """
    if 0 in waypoints and tuple(waypoints[0])!=tuple(start[:2]):return []
    prev=0;origin=tuple(start[:2]);out=[]
    for n,goal in sorted(waypoints.items()):
        goal=tuple(goal)
        if n==0:continue
        states={(0,0)}
        for c in commands[prev:n]:
            dx,dy=DIRECTIONS[c['direction']&7];states|={(x+dx,y+dy) for x,y in states}
        delta=tuple(b-a for a,b in zip(origin,goal));dist=min(max(abs(x-delta[0]),abs(y-delta[1])) for x,y in states)
        out.append(dict(start_command_count=prev,end_command_count=n,commands=n-prev,start_xy=origin,end_xy=goal,observed_displacement=delta,attainable_displacements=len(states),minimum_unrepresented_xy_tiles=dist,endpoint_possible=dist==0))
        prev=n;origin=goal
    return out

def report_case(start,end,cmds,effects):
    w,c=checkpoints(cmds,effects,end['xyz']);baseline=solve(start['xyz'],start['direction'],cmds,{len(cmds):end['xyz']});conditional=solve(start['xyz'],start['direction'],cmds,w) if not c else dict(status='conflicting_waypoints',conflicts=c)
    # Hold out one auxiliary observation at a time, not the end anchor.
    loo=[]
    for e in effects:
        ww,cc=checkpoints(cmds,[q for q in effects if q['index']!=e['index']],end['xyz']);r=solve(start['xyz'],start['direction'],cmds,ww) if not cc else dict(status='conflict');i=bisect.bisect_left([q['index'] for q in cmds],e['index']);opts=r['positions'][i-1] if i and r['status']=='conditional' else [tuple(start['xyz'][:2])] if i==0 and r['status']=='conditional' else [];truth=tuple(e['xyz'][:2]);loo.append(dict(effect=e,candidates=opts,covered=truth in opts,exact_singleton=opts==[truth]))
    return dict(start=start,end=end,commands=[q['index'] for q in cmds],effect_waypoints=effects,endpoint_only=baseline,with_effects=conditional,leave_one_effect_out=loo,optimistic_gap_audit=gap_audit(start['xyz'],cmds,w) if not c else [])

def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('v85',type=Path);ap.add_argument('output',type=Path);a=ap.parse_args();a.output.mkdir(parents=True,exist_ok=True)
    ts=json.loads((a.v85/'position_timeline.json').read_text());fx=[e['evidence'] for e in json.loads((a.v85/'effect_validation.json').read_text())];m=json.loads((a.v85/'mismatches.json').read_text());src=json.loads((a.v85/'report.json').read_text());out=[];summary=[]
    for r in m:
        if r['kind'] not in ('unexplained_xy_disagreement','displacement_exceeds_command_count'):continue
        x,y=r['start'],r['end'];cmds=[q for q in ts if x['index']<q['index']<y['index'] and q['source']=='ack_prediction'];effects=[e for e in fx if x['index']<e['index']<y['index']];assert len(cmds)==r['commands']
        result=report_case(x,y,cmds,effects);out.append(result);b=result['endpoint_only'];c=result['with_effects'];summary.append(dict(start_ms=x['time_ms'],end_ms=y['time_ms'],commands=len(cmds),effects=len(effects),endpoint_status=b['status'],endpoint_exceptions=b.get('min_exceptions'),conditional_status=c['status'],conditional_exceptions=c.get('min_exceptions'),conditional_paths=c.get('path_count'),conditional_singletons=sum(len(q)==1 for q in c.get('positions',[])),loo_covered=sum(q['covered'] for q in result['leave_one_effect_out']),loo_singletons=sum(q['exact_singleton'] for q in result['leave_one_effect_out']),impossible_gaps=sum(not q['endpoint_possible'] for q in result['optimistic_gap_audit']),minimum_unrepresented_xy_tiles=sum(q['minimum_unrepresented_xy_tiles'] for q in result['optimistic_gap_audit'])))
    rep=dict(recording_sha256=src['recording_sha256'],intervals=summary,limitations=['XY only; no terrain checks. Minimum exceptions are not proven historical actions.','Effect coordinates are conditional observations, potentially stale.','No inserted moves, new timestamps, or movement across relocation boundaries.','Prior timeline and native playback unchanged.'])
    write(a.output/'report.json',rep);write(a.output/'conditional_paths.json',out);print(json.dumps(rep,indent=2))
if __name__=='__main__':main()

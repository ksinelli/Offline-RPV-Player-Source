"""Acknowledgment-consistent conditional XY reconstruction, no playback changes.
Strict: heading change turns, repeated heading steps (historical Razor model).
Turn-step sensitivity: heading change MAY step, repeated heading MUST step.
Permissive legacy diagnostic: arbitrary holds allowed; never a valid ACK path.
Absolute anchors immutable. Auxiliary observations may have bounded timing.
"""
import argparse, collections, json
from pathlib import Path
from offline_rpv import DIRECTIONS
from rpv_effect_window_v122 import windows, solve as legacy_solve
from rpv_movement_reconstruction_v71 import write, digest


def actions(facing, direction, model):
    if model not in ('turn_first','turn_or_step'): raise ValueError('unknown ACK policy')
    if (facing&7)==(direction&7): return (True,)
    return (False,) if model=='turn_first' else (False,True)


def solve(start,facing,commands,end,observations=(),*,model='turn_first',max_states=100000,max_total=1000000):
    """Minimize changed-heading steps; no repeated-heading holds permitted.
    Count distinct optimal command action histories, not observation assignments.
    Endpoint, if provided, has exact XY; end=None supports relocation prefixes.
    """
    actions(facing,facing,model)
    if min(max_states,max_total)<1: raise ValueError('invalid search budget')
    start=tuple(start[:2]); end=tuple(end[:2]) if end is not None else None
    n=len(commands); obs=list(observations); m=len(obs)
    if any(not 0<=e['lo']<=e['hi']<=n for e in obs): raise ValueError('bad observation window')
    def advance(q,j,k):
        while j<m:
            e=obs[j]
            if k>e['hi']: return None
            if k<e['lo'] or q!=tuple(e['xyz'][:2]): break
            j+=1
        return j
    j=advance(start,0,0)
    if j is None: return dict(status='no_path',at=0)
    initial=(*start,j); layers=[{initial:(0,1)}]; back=[]; total=1; f=facing&7
    for k,c in enumerate(commands,1):
        d=c['direction']&7; dx,dy=DIRECTIONS[d]; choices=actions(f,d,model); changed=d!=f; f=d
        states={}; parents=collections.defaultdict(set)
        for p,(cost,count) in layers[-1].items():
            for move in choices:
                q=(p[0]+dx*move,p[1]+dy*move)
                if end is not None and max(abs(q[a]-end[a]) for a in (0,1))>n-k: continue
                z=advance(q,p[2],k)
                if z is None: continue
                if z<m and max(abs(q[a]-obs[z]['xyz'][a]) for a in (0,1))>obs[z]['hi']-k: continue
                key=(*q,z); score=cost+bool(changed and move); old=states.get(key)
                if old is None or score<old[0]: states[key]=(score,count); parents[key]={(p,move)}
                elif score==old[0]: states[key]=(score,old[1]+count); parents[key].add((p,move))
                if len(states)>max_states or total+len(states)>max_total: return dict(status='budget_exceeded',at=k)
        if not states: return dict(status='no_path',at=k)
        total+=len(states); layers.append(states); back.append(parents)
    finals={q:v for q,v in layers[-1].items() if q[2]==m and (end is None or q[:2]==end)}
    if not finals: return dict(status='no_path',at=n)
    cost=min(v[0] for v in finals.values()); viable={q for q,v in finals.items() if v[0]==cost}; count=sum(finals[q][1] for q in viable)
    positions=[]; moves=[]; assigned=[set() for _ in obs]
    for k in range(n,0,-1):
        positions.append(sorted({q[:2] for q in viable})); tr=set()
        for q in viable:
            for p,move in back[k-1][q]:
                tr.add((p,move))
                for a in range(p[2],q[2]): assigned[a].add(k)
        moves.append(sorted({move for _,move in tr})); viable={p for p,_ in tr}
    assert viable=={initial}
    for a in range(initial[2]): assigned[a].add(0)
    return dict(status='conditional',min_changed_heading_steps=cost,path_count=count,positions=positions[::-1],move_options=moves[::-1],earliest_match_counts=[sorted(s) for s in assigned])


def audit(timeline,effects,mismatches):
    by_end={r['end']['index']:r['kind'] for r in mismatches if r.get('end') is not None}
    start=timeline[0]; cmd=[]; rows=[]; totals=collections.Counter(); fx_index=0
    assert start['source']=='bootstrap'
    for end in timeline[1:]:
        if end['source']=='ack_prediction': cmd.append(end); continue
        if end['source']!='absolute_packet': raise ValueError('unknown timeline source')
        if end['index']<=start['index']: raise ValueError('nonmonotonic anchors')
        eff=[]
        while fx_index<len(effects) and effects[fx_index]['index']<end['index']:
            e=effects[fx_index]; fx_index+=1
            if start['index']<e['index']: eff.append(e)
        kind=cmd[0]['interval'] if cmd else by_end.get(end['index'],'no_commands')
        if any(c['interval']!=kind or c['end_anchor_index']!=end['index'] for c in cmd): raise ValueError('inconsistent interval')
        f=start['direction']&7; xy=tuple(start['xyz'][:2]); prefix=[]; repeated=0
        for c in cmd:
            d=c['direction']&7; dx,dy=DIRECTIONS[d]; move=d==f; repeated+=move; f=d
            xy=(xy[0]+dx*move,xy[1]+dy*move); prefix.append(xy)
        # A teleport destination is not a continuous-motion end constraint.
        relocation=kind in ('paired_teleport_departure','ctf_arena_entry_candidate','ctf_respawn_return','living_supply_return_candidate')
        goal=None if relocation else end['xyz']; match=xy==tuple(end['xyz'][:2]); facing_match=f==(end['direction']&7)
        row=dict(start=start,end=end,kind=kind,commands=len(cmd),repeated_heading_commands=repeated,changed_heading_commands=len(cmd)-repeated,strict_predicted_end_xy=xy,strict_matches_absolute_xy=match,strict_matches_absolute_facing=facing_match,relocation_candidate=relocation,auxiliary_count=len(eff))
        totals['anchor_intervals']+=1;totals['command_intervals']+=bool(cmd); totals['commands_bracketed']+=len(cmd)
        totals['relocation_intervals']+=relocation
        if relocation:
            row['strict_prefix']=prefix
        else:
            totals['nonrelocation_intervals']+=1; totals['strict_xy_matches']+=match
            totals['strict_xy_command_intervals']+=bool(cmd) and match
            totals['strict_xy_and_facing_matches']+=match and facing_match
            totals['nonrelocation_command_intervals']+=bool(cmd)
            totals['strict_facing_mismatch']+=not facing_match
            row['variants']={}
            # Strict baseline is deterministic; no need to fit alternate paths
            # when it already matches. Test auxiliary timing independently.
            for lag in (0,250,500,1000):
                w=windows(cmd,eff,lag,lag)
                r=solve(start['xyz'],start['direction'],cmd,goal,w,model='turn_first')
                row['variants'][f'strict_{lag}ms']=r
                if not match or (lag in (0,1000) and r['status']!='conditional'):
                    row['variants'][f'turn_or_step_{lag}ms']=solve(start['xyz'],start['direction'],cmd,goal,w,model='turn_or_step')
            if not match:
                relaxed=solve(start['xyz'],start['direction'],cmd,goal,model='turn_or_step')
                old=legacy_solve(start['xyz'],start['direction'],cmd,goal,[],max_cost=len(cmd))
                row['endpoint_turn_or_step']=relaxed;row['endpoint_legacy_permissive']=old
                totals['strict_mismatch_relaxed_feasible']+=relaxed['status']=='conditional'
                totals['strict_mismatch_legacy_feasible']+=old['status']=='conditional'
                totals['strict_mismatch_requires_hold_in_legacy_model']+=old['status']=='conditional' and relaxed['status']=='no_path'
            totals['strict_exact_effect_compatible']+=row['variants']['strict_0ms']['status']=='conditional'
            totals['strict_1000ms_effect_compatible']+=row['variants']['strict_1000ms']['status']=='conditional'
        rows.append(row); start=end;cmd=[]
    totals['unbracketed_commands']=len(cmd)
    return dict(totals),rows


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('v85',type=Path);p.add_argument('out',type=Path);a=p.parse_args()
    names=('position_timeline.json','effect_validation.json','mismatches.json','report.json')
    t,ev,m,meta=[json.loads((a.v85/n).read_text()) for n in names]
    effects=sorted([q['evidence'] for q in ev],key=lambda e:e['index'])
    totals,rows=audit(t,effects,m)
    assert totals['commands_bracketed']+totals['unbracketed_commands']==meta['commands']
    assert totals['anchor_intervals']==meta['absolute_packets']
    def compact(r): return {k:v for k,v in r.items() if k not in ('positions','move_options','earliest_match_counts')}
    cases=[]
    for r in rows:
        if r['relocation_candidate'] or r['strict_matches_absolute_xy']: continue
        cases.append(dict(start_ms=r['start']['time_ms'],end_ms=r['end']['time_ms'],kind=r['kind'],commands=r['commands'],repeated_heading_commands=r['repeated_heading_commands'],strict_predicted_end_xy=r['strict_predicted_end_xy'],observed_end_xy=r['end']['xyz'][:2],end_facing_matches=r['strict_matches_absolute_facing'],endpoint_turn_or_step=compact(r['endpoint_turn_or_step']),endpoint_legacy_permissive=compact(r['endpoint_legacy_permissive']),variants={k:compact(v) for k,v in r['variants'].items()}))
    report=dict(recording_sha256=meta['recording_sha256'],inputs={n:digest(a.v85/n) for n in names},totals=totals,nonrelocation_xy_mismatches=cases,limitations=['Archived Razor v4 recorder and turn-first model are corroborating evidence, not verified exact executable identity.','All inference conditional; turn_or_step is sensitivity only, not established original client behavior.','Legacy arbitrary holds are counterfactual only. No collision-based rejection, invented moves or timestamp changes.','Relocation candidates inherited from v85, not verified teleport boundaries.','XY only; facing disagreement recorded independently, no raw anchor changed. Symmetric auxiliary windows are not causal schedules.'])
    a.out.mkdir(parents=True,exist_ok=True);write(a.out/'report.json',report);write(a.out/'intervals.json',rows);print(json.dumps(report,indent=2))
if __name__=='__main__':main()

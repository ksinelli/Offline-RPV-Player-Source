"""Bounded auxiliary-coordinate timing hypotheses, not a playback adapter.
Absolute anchors and all ACK directions/order are immutable. Effects may match an
ordered command-state within a declared window. No timestamps are rewritten.
"""
import argparse,bisect,collections,itertools,json
from pathlib import Path
from offline_rpv import DIRECTIONS
from rpv_movement_reconstruction_v71 import write,digest


def windows(commands,effects,lag_ms=0,lead_ms=0):
    if min(lag_ms,lead_ms)<0:raise ValueError('negative window')
    ids=[c['index'] for c in commands];times=[c['time_ms'] for c in commands]
    if ids!=sorted(set(ids)) or times!=sorted(times):raise ValueError('unordered commands')
    out=[]
    for e in sorted(effects,key=lambda e:e['index']):
        k=bisect.bisect_left(ids,e['index']);t=e['time_ms']
        # State at earliest time is the immediately preceding ACK, not necessarily
        # an ACK inside the window. At zero use original packet ordering.
        lo=min(k,bisect.bisect_right(times,t-lag_ms)) if lag_ms else k
        hi=max(k,bisect.bisect_right(times,t+lead_ms)) if lead_ms else k
        out.append(dict(index=e['index'],xyz=e['xyz'],time_ms=t,exact_count=k,lo=lo,hi=hi))
    return out


def solve(start,facing,commands,end,observations,max_states=100000,max_cost=12):
    """Minimum deviations and all optimal states. Greedy earliest observation
    satisfaction is lossless for fixed path and nondecreasing observation order;
    count movement sequences, not different assignments of the same sequence.
    """
    start=tuple(start[:2]);goal=tuple(end[:2]);n=len(commands);obs=list(observations);m=len(obs)
    if any(not 0<=e['lo']<=e['hi']<=n for e in obs):raise ValueError('bad window')
    def advance(q,j,k):
        while j<m:
            e=obs[j]
            if k>e['hi']:return None
            if k<e['lo'] or q!=tuple(e['xyz'][:2]):break
            j+=1
        return j
    j=advance(start,0,0)
    if j is None:return dict(status='no_path_under_model',at=0)
    initial=(*start,j);layers=[{initial:(0,1)}];back=[];f=facing&7
    for k,c in enumerate(commands,1):
        d=c['direction']&7;dx,dy=DIRECTIONS[d];expected=d==f;f=d
        states={};parents=collections.defaultdict(set)
        for p,(cost,count) in layers[-1].items():
            for move in (False,True):
                q=(p[0]+dx*move,p[1]+dy*move);v=cost+(move!=expected)
                if v>max_cost or max(abs(q[a]-goal[a]) for a in (0,1))>n-k:continue
                z=advance(q,p[2],k)
                if z is None:continue
                # If next observation cannot be reached before its deadline, prune.
                if z<m and max(abs(q[a]-obs[z]['xyz'][a]) for a in (0,1))>obs[z]['hi']-k:continue
                key=(*q,z);old=states.get(key)
                if old is None or v<old[0]:states[key]=(v,count);parents[key]={(p,move)}
                elif v==old[0]:states[key]=(v,old[1]+count);parents[key].add((p,move))
                if len(states)>max_states:return dict(status='budget_exceeded',at=k)
        if not states:return dict(status='no_path_under_model',at=k)
        layers.append(states);back.append(parents)
    final=(*goal,m)
    if final not in layers[-1]:return dict(status='no_path_under_model',at=n)
    cost,count=layers[-1][final];viable={final};positions=[];actions=[];assign=[set() for _ in obs]
    for k in range(n,0,-1):
        positions.append(sorted({q[:2] for q in viable}));trans=set()
        for q in viable:
            for p,move in back[k-1][q]:
                trans.add((p,move))
                for a in range(p[2],q[2]):assign[a].add(k)
        actions.append(sorted({move for _,move in trans}));viable={p for p,_ in trans}
    assert viable=={initial}
    for a in range(initial[2]):assign[a].add(0)
    return dict(status='conditional',min_exceptions=cost,path_count=count,positions=list(reversed(positions)),move_options=list(reversed(actions)),earliest_match_counts=[sorted(s) for s in assign])


def evaluate(timeline,effects,mismatches):
    cases=[]
    for r in mismatches:
        if r['kind'] not in ('unexplained_xy_disagreement','displacement_exceeds_command_count'):continue
        s,e=r['start'],r['end'];cmd=[q for q in timeline if s['index']<q['index']<e['index'] and q['source']=='ack_prediction'];fx=[q for q in effects if s['index']<q['index']<e['index']]
        assert len(cmd)==r['commands']
        variants=[]
        for lag,lead in [(0,0),(125,0),(250,0),(500,0),(0,125),(0,250),(0,500),(125,125),(250,250),(500,500),(1000,1000)]:
            w=windows(cmd,fx,lag,lead);res=solve(s['xyz'],s['direction'],cmd,e['xyz'],w)
            variants.append(dict(lag_ms=lag,lead_ms=lead,observations=w,**res))
        # Identify minimal sets of contradictory auxiliary constraints, without
        # privileging or deleting them in actual playback. Bounded combinatorics.
        omission=[]
        if len(fx)<=8 and fx and variants[-2]['status']=='no_path_under_model':
            w=windows(cmd,fx,500,500)
            for count in range(1,len(w)+1):
                for removed in itertools.combinations(range(len(w)),count):
                    result=solve(s['xyz'],s['direction'],cmd,e['xyz'],[q for i,q in enumerate(w) if i not in removed])
                    if result['status']=='conditional':
                        omission.append(dict(omitted_indices=[w[i]['index'] for i in removed],min_exceptions=result['min_exceptions'],path_count=result['path_count'],singletons=sum(len(q)==1 for q in result['positions'])))
                if omission:break
        unrestricted=solve(s['xyz'],s['direction'],cmd,e['xyz'],variants[-1]['observations'],max_cost=len(cmd))
        cases.append(dict(start=s,end=e,command_indices=[q['index'] for q in cmd],variants=variants,diagnostic_omissions_at_500ms=omission,unrestricted_1000ms=unrestricted))
    return cases


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('v85',type=Path);p.add_argument('out',type=Path);a=p.parse_args();a.out.mkdir(parents=True,exist_ok=True)
    def read(f):return json.loads((a.v85/f).read_text())
    t=read('position_timeline.json');fx=[q['evidence'] for q in read('effect_validation.json')];m=read('mismatches.json');cases=evaluate(t,fx,m)
    summary=[]
    for c in cases:
        summary.append(dict(start_ms=c['start']['time_ms'],end_ms=c['end']['time_ms'],commands=len(c['command_indices']),effects=len(c['variants'][0]['observations']),diagnostic_omissions_at_500ms=c['diagnostic_omissions_at_500ms'],unrestricted_1000ms_status=c['unrestricted_1000ms']['status'],variants=[{k:v for k,v in r.items() if k not in ('positions','move_options','observations','earliest_match_counts')}|dict(singletons=sum(len(q)==1 for q in r.get('positions',[]))) for r in c['variants']]))
    report=dict(inputs={f:digest(a.v85/f) for f in ('position_timeline.json','effect_validation.json','mismatches.json')},cases=summary,limitations=['Conditional XY paths, no Z/collision/animation proof.','Future matches are diagnostic only; neither timing offsets nor action hypotheses are applied.','No cross-anchor movement, extra ACKs or timestamps.','Window search is not independent validation.'])
    write(a.out/'conditional_paths.json',cases);write(a.out/'report.json',report)
    for c in summary:
        print(c['start_ms'],c['end_ms'],c['commands'],c['effects'],[(r['lag_ms'],r['lead_ms'],r.get('min_exceptions'),r.get('path_count'),r['singletons']) for r in c['variants'] if r['status']=='conditional'])
if __name__=='__main__':main()

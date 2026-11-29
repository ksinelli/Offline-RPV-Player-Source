"""Offline change-point diagnostics: test one unexplained endpoint offset.
An offset is a hypothesis about missing state, NOT a movement event or teleport.
No edit to commands, packets, or native playback. Radius evidence remains soft.
"""
import argparse, bisect, collections, json
from pathlib import Path
from rpv_inspector import inspect, parse_events
from rpv_portable_movement_v129 import extract
from rpv_portable_evidence_v132 import audit as portable_audit
from rpv_remote_rank_v143 import observations, distance
from rpv_parallel_elevation_v121 import LIVING


def scan(samples, start, end, delta, radius=18):
    """All cuts between successive evidence packets. Cut is first shifted index.
    samples=(index,time,serial,local_xy,remote_xy,slack). No cut within a packet.
    Return inclusive ranges of packet indices at which the shift could begin.
    A final-boundary-only correction is always included, even without witnesses.
    """
    if radius<1 or start>=end or len(delta)!=2:raise ValueError('invalid scan policy')
    indices=[s[0] for s in samples]
    if any(not start<i<end for i in indices) or any(a>=b for a,b in zip(indices,indices[1:])):raise ValueError('unordered sample indices')
    before=[];after=[]
    for i,t,s,q,p,slack in samples:
        if slack<0:raise ValueError('negative timing slack')
        before.append(int(distance(q,p)>radius+slack));after.append(int(distance((q[0]+delta[0],q[1]+delta[1]),p)>radius+slack))
    score=sum(after); best=score; ranges=[]; all_ranges=[]
    # For gap j, samples <j are unshifted. All positions between sample packets score identically.
    for j in range(len(samples)+1):
        lo=(indices[j-1] if j else start)+1;hi=indices[j] if j<len(samples) else end
        all_ranges.append((lo,hi,score))
        if score<best:best=score;ranges=[]
        if score==best:
            if ranges and ranges[-1][1]+1==lo:ranges[-1][1]=hi
            else:ranges.append([lo,hi])
        if j<len(samples):score+=before[j]-after[j]
    return dict(baseline=sum(before),shifted_from_start=sum(after),best=best,best_cut_ranges=ranges,score_runs=all_ranges,observations=len(samples))


def score_at(scan_result,cut):
    for lo,hi,s in scan_result['score_runs']:
        if lo<=cut<=hi:return s
    raise ValueError('cut outside interval')


def heldout(samples,start,end,delta,radius):
    """Two deterministic disjoint serial folds. A tied training optimum reports
    the entire range of holdout scores, not the best holdout-selected cut."""
    out=[]
    for parity in (0,1):
        tr=[s for s in samples if s[2]%2==parity];te=[s for s in samples if s[2]%2!=parity]
        if not tr or not te:continue
        fit=scan(tr,start,end,delta,radius);test=scan(te,start,end,delta,radius)
        vals=[cost for lo,hi,cost in test['score_runs'] if any(a<=hi and b>=lo for a,b in fit['best_cut_ranges'])]
        out.append(dict(training_serial_parity=parity,training_observations=len(tr),heldout_observations=len(te),training_best=fit['best'],training_baseline=fit['baseline'],heldout_baseline=test['baseline'],heldout_score_range=[min(vals),max(vals)],training_cut_ranges=fit['best_cut_ranges']))
    return out


def audit(path):
    info=inspect(path);_,_,fx,_,n,player=extract(info);obs=observations(info,player);result,_=portable_audit(path)
    events=parse_events(info)['events'];rows=result['rows'];by={r['index']:i for i,r in enumerate(rows)}
    skip={c['end_index'] for c in result['relocation_cases'] if c['classification']!='unresolved'}|{c['end_index'] for c in result['recall_cases'] if c['classification']=='recall_supported_relocation_candidate'}
    cases=[]
    for iv in result['intervals']:
        if iv['end_index'] is None or iv['status']!='unresolved' or iv['end_index'] in skip:continue
        a,b=by[iv['start_index']],by[iv['end_index']];s,e=rows[a],rows[b];cmd=rows[a+1:b]
        if not cmd or s['body'] not in LIVING or e['body'] not in LIVING:continue
        if not iv['endpoint_facing_matches']:continue
        base=[s['recorded_xyz'][:2]]+[r['strict_diagnostic_xy'] for r in cmd];indices=[r['index'] for r in cmd];times=[r['time_ms'] for r in cmd];d=tuple(x-y for x,y in zip(e['recorded_xyz'][:2],base[-1]))
        if d==(0,0):continue
        fresh=[(i,t,ser,base[bisect.bisect_left(indices,i)],p,0) for i,t,ser,p,_ in obs if s['index']<i<e['index']]
        policies=[]
        for rad,jitter in ((18,0),(20,0),(18,250)):
            samples=[(i,t,ser,q,p,bisect.bisect_right(times,t+jitter)-bisect.bisect_left(times,t-jitter) if jitter else 0) for i,t,ser,q,p,_ in fresh]
            z=scan(samples,s['index'],e['index'],d,rad);z.pop('score_runs')
            z['cut_time_ranges_ms']=[[events[lo]['time_ms'],events[hi]['time_ms']] for lo,hi in z['best_cut_ranges']]
            z.update(radius=rad,jitter_ms=jitter,heldout=heldout(samples,s['index'],e['index'],d,rad));policies.append(z)
        # Attached local effects only, never infer identity from proximity. They
        # remain separate because the coordinates may not be simultaneous.
        attached=[]
        for f in fx:
            i=f['index'];p=(f['source_x'],f['source_y']);q=base[bisect.bisect_left(indices,i)]
            if s['index']<i<e['index'] and f['kind']==3 and f['source_serial']==player and f['target_serial']==0 and (f['source_x'],f['source_y'],f['source_z'])==(f['target_x'],f['target_y'],f['target_z']):
                attached.append(dict(index=i,time_ms=f['time_ms'],graphic=f['graphic'],effect_xyz=[*p,f['source_z']],strict_xy=q,offset_xy=[p[0]-q[0],p[1]-q[1]]))
        bins=collections.defaultdict(lambda:[0,0,0])
        for i,t,ser,q,p,_ in fresh:
            z=bins[(t-s['time_ms'])//2000];z[0]+=1;z[1]+=distance(q,p)>18;z[2]+=distance((q[0]+d[0],q[1]+d[1]),p)>18
        cases.append(dict(start_ms=s['time_ms'],end_ms=e['time_ms'],start_index=s['index'],end_index=e['index'],commands=len(cmd),strict_endpoint=base[-1],recorded_endpoint=e['recorded_xyz'],offset=d,policies=policies,attached_effects=attached,two_second_bins=[dict(start_ms=s['time_ms']+2000*k,observations=v[0],baseline_exceedances=v[1],shifted_exceedances=v[2]) for k,v in sorted(bins.items())]))
    return dict(recording=Path(path).name,recording_sha256=result['recording_sha256'],packet_events=n,cases=cases,limits=['One constant offset is a sensitivity hypothesis, not a historical movement command; no path promoted.','All packet gaps are scored; no claim about an exact time inside a tied gap.','Serial folds are correlated observations, not independent ground truth.','Attached effects are auxiliary observations, not absolute anchors.'])

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('output',type=Path);p.add_argument('recordings',nargs='+',type=Path);a=p.parse_args();a.output.mkdir(parents=True,exist_ok=True);r=[audit(x) for x in a.recordings];(a.output/'report.json').write_text(json.dumps(r,indent=2)+'\n')
    for v in r:
        print(v['recording'],len(v['cases']))
        for c in v['cases']:
            print(c['start_ms'],c['end_ms'],c['offset'],[(z['baseline'],z['best'],z['cut_time_ranges_ms']) for z in c['policies']],c['attached_effects'])

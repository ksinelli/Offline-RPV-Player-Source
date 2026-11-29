"""Characterize observed camera jumps, including independent elevation phases.
No fitting of movement paths or changes to replay timestamps."""
import collections,json,argparse
from pathlib import Path
import numpy as np
from rpv_obs_validation_v85 import project

def slope_pair_options(u,v,step,tolerance=1.5):
    """Two half-planar jumps with independently quantized Z contribution.
    This checks a hypothesis, not a claim about when the client's Z changes."""
    a,b=step['from_xyz'],step['endpoint_xyz'];dx,dy,dz=np.subtract(b,a)
    if not (max(abs(dx),abs(dy))==1 and abs(dz)<=5):return []
    planar=project([dx,dy,0])/2;out=[]
    for za in range(min(0,dz),max(0,dz)+1):
        zb=dz-za
        if np.linalg.norm(np.array(u)-planar-[0,4*za])<=tolerance and np.linalg.norm(np.array(v)-planar-[0,4*zb])<=tolerance:out.append([int(za),int(zb)])
    return out

def candidates(rows,steps,window=200):
    """List all adjacent nonzero jump pairs with compatible recorded steps.
    Overlap and multiple event candidates are deliberately retained here."""
    prev=None;out=[]
    for i,r in enumerate(rows):
        if r.get('shift') is None or r.get('rpv_ms') is None:prev=None;continue
        if i and r['obs_ms']-rows[i-1]['obs_ms']>40:prev=None
        if np.linalg.norm(r['shift'])<=.5:continue
        if prev is not None:
            a=rows[prev];dt=r['obs_ms']-a['obs_ms'];t0=a['rpv_ms'];t1=r['rpv_ms']
            if 20<=dt<=250 and 0<t1-t0<=350:
                opts=[]
                for s in steps:
                    if not t0-window<=s['time_ms']<=t1+window:continue
                    for za,zb in slope_pair_options(a['shift'],r['shift'],s):opts.append(dict(event_index=s['index'],event_ms=s['time_ms'],z_first=za,z_second=zb))
                if opts:out.append(dict(first_row=prev,second_row=i,first_shift=a['shift'],second_shift=r['shift'],hold_ms=dt,candidates=opts))
        prev=i
    return out

def summarize(report,steps):
    w=[]
    for a in report['windows']:
        rows=a['rows'];pairs=candidates(rows,steps);jump_count=collections.Counter(tuple(r['shift']) for r in rows if r.get('shift') is not None and np.linalg.norm(r['shift'])>.5)
        usage=collections.Counter(i for p in pairs for i in (p['first_row'],p['second_row']));event_use=collections.Counter(c['event_index'] for p in pairs for c in p['candidates'])
        unique=[p for p in pairs if len(p['candidates'])==1 and usage[p['first_row']]==usage[p['second_row']]==1 and event_use[p['candidates'][0]['event_index']]==1]
        w.append(dict(start=a['start'],histogram=[dict(shift=list(k),count=v) for k,v in sorted(jump_count.items())],horizontal_11=int(sum(v for (x,y),v in jump_count.items() if abs(x)==11)),vertical_only_4=jump_count[(0.,4.)]+jump_count[(0.,-4.)],candidate_pairs=pairs,isolated_unique_pairs=unique))
    return dict(windows=w,limitations=['Pairing only consecutive nonzero jumps excludes separate vertical-only phases between the two planar phases.','Candidates can overlap and are not an event count; isolated unique pairs reject overlapping jumps and repeated event matches.','Z phase splitting is a tested hypothesis, not an exact duration rule.'])

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('report',type=Path);p.add_argument('intents',type=Path);p.add_argument('output',type=Path);a=p.parse_args();steps=[s for s in json.loads(a.intents.read_text())['events'] if s['action']=='step'];result=summarize(json.loads(a.report.read_text()),steps);a.output.write_text(json.dumps(result,indent=2)+'\n')
    for w in result['windows']:print(w['start'],'half-x',w['horizontal_11'],'vertical-only',w['vertical_only_4'],'pairs',len(w['candidate_pairs']),'isolated',len(w['isolated_unique_pairs']),'slope-isolated',sum(any(c['z_first'] or c['z_second'] for c in p['candidates']) for p in w['isolated_unique_pairs']))
if __name__=='__main__':main()

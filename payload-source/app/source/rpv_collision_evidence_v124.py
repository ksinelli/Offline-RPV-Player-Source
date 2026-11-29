"""Packet-ordered Wall of Stone occupancy and conditional XY path scoring.
No client collision semantics, fabricated expiry, or playback mutations.
"""
import argparse, collections, hashlib, json
from pathlib import Path
from offline_rpv import DIRECTIONS
from rpv_wall_expiry_v69 import is_wall
from rpv_movement_reconstruction_v78 import life
from rpv_movement_reconstruction_v71 import write


def xyz(i): return tuple(i[k] for k in 'xyz')

class WallIndex:
    def __init__(self, boot, feed):
        self.byxy=collections.defaultdict(list); self.active={}; self.rows=[]
        self.times={(feed['initial_packet_index']-1):boot['world']['time_ms']}
        for i in boot['world']['items']:
            if is_wall(i): self.open(i,(feed['initial_packet_index']-1),None)
        prev=(feed['initial_packet_index']-1); pt=boot['world']['time_ms']
        for e in feed['events']:
            k,t=e['index'],e['time_ms']
            if k<=prev or t<pt or e.get('recorded_packet_id',e['packet_id'])!=e['packet_id']: raise ValueError('not original ordered feed')
            prev,pt=k,t;self.times[k]=t
            for s in e['items_remove']: self.close(s,k,t,'remove')
            for i in e['items_upsert']:
                s=i['serial'];old=self.active.get(s)
                if old and is_wall(i) and old['xyz']==xyz(i):
                    old['last_index']=k;old['last_ms']=t;continue
                if old:self.close(s,k,t,'changed')
                if is_wall(i):self.open(i,k,t)
    def open(self,i,k,t):
        r=dict(serial=i['serial'],xyz=xyz(i),start_index=k,start_ms=t,last_index=k,last_ms=t,end_index=None,end_ms=None,end_reason=None)
        self.rows.append(r);self.byxy[r['xyz'][:2]].append(r);self.active[i['serial']]=r
    def close(self,s,k,t,reason):
        r=self.active.pop(s,None)
        if r:r.update(end_index=k,end_ms=t,end_reason=reason)
    def at(self,xy,k,*,after=False):
        # Before packet by default. Same timestamp alone cannot order events.
        return [r for r in self.byxy.get(tuple(xy[:2]),()) if (r['start_index']<=k if after else r['start_index']<k) and (r['end_index'] is None or (k<r['end_index'] if after else k<=r['end_index']))]
    def recent(self,xy,k,bound):
        return [r for r in self.at(xy,k) if r['start_ms'] is not None and self.times[k]-r['start_ms']<=bound]
    def calibrate(self):
        # Same-recording hypothesis only; refuse if too few explicit examples.
        durations=[r['end_ms']-r['start_ms'] for r in self.rows if r['start_ms'] is not None and r['end_reason']=='remove']
        refresh=[r['last_ms']-r['start_ms'] for r in self.rows if r['start_ms'] is not None]
        if len(durations)<30:return None
        return ((max(durations+refresh)//100)+1)*100

def remote_contacts(boot,feed,wall,bound):
    last={m['serial']:(xyz(m),m['body'],boot['world']['time_ms']) for m in boot['world']['mobiles']};rows=[];counts=collections.Counter();player=boot['world']['player_serial']
    for e in feed['events']:
        k,t=e['index'],e['time_ms']
        for s in e['mobiles_remove']:last.pop(s,None)
        if e['packet_id'] not in (0x20,0x77,0x78):continue
        for m in e['mobiles_upsert']:
            s=m['serial'];q=xyz(m);body=m['body'];old=last.get(s);last[s]=(q,body,t)
            if s==player or e['packet_id']!=0x77 or not old or body!=old[1] or life(body)=='unknown' or not 0<=t-old[2]<=750:continue
            p=old[0]
            if (q[0]-p[0],q[1]-p[1]) not in DIRECTIONS or abs(q[2]-p[2])>5:continue
            mode=life(body);counts[mode+'_steps']+=1
            active=wall.at(q,k);recent=wall.recent(q,k,bound) if bound is not None else []
            for label,a in [('packet_present',active),('age_filtered',recent)]:
                counts[mode+'_'+label+'_xy']+=bool(a)
                counts[mode+'_'+label+'_xyz']+=any(r['xyz']==q for r in a)
            if active:rows.append(dict(index=k,time_ms=t,serial=s,life=mode,source=p,destination=q,wall_serials=[r['serial'] for r in active],same_z=[r['serial'] for r in active if r['xyz']==q],recent_same_z=[r['serial'] for r in recent if r['xyz']==q]))
    return dict(counts),rows


def solve(start,facing,commands,end,contacts,*,hard=False,max_states=100000,max_total=1000000):
    """Minimize turn-first exceptions first, then possible XY contacts.
    Hard rejection is a counterfactual comparison only. Preserve optimal ties.
    """
    start=tuple(start[:2]);end=tuple(end[:2]);n=len(commands);f=facing&7
    if max_states<1 or max_total<1:raise ValueError('invalid budget')
    layers=[{start:((0,0),1)}];back=[];total=1
    for k,c in enumerate(commands,1):
        d=c['direction']&7;dx,dy=DIRECTIONS[d];expected=d==f;f=d;states={};parents=collections.defaultdict(set)
        for p,(cost,count) in layers[-1].items():
            for move in (False,True):
                q=(p[0]+dx*move,p[1]+dy*move)
                if max(abs(q[a]-end[a]) for a in (0,1))>n-k:continue
                hit=bool(move and q in contacts.get(c['index'],()))
                if hard and hit:continue
                score=(cost[0]+(move!=expected),cost[1]+hit);old=states.get(q)
                if old is None or score<old[0]:states[q]=(score,count);parents[q]={(p,move)}
                elif score==old[0]:states[q]=(score,old[1]+count);parents[q].add((p,move))
                if len(states)>max_states or total+len(states)>max_total:return dict(status='budget_exceeded',at=k)
        if not states:return dict(status='no_path',at=k)
        total+=len(states);layers.append(states);back.append(parents)
    if end not in layers[-1]:return dict(status='no_path',at=n)
    score,count=layers[-1][end];viable={end};positions=[];actions=[]
    for k in range(n,0,-1):
        positions.append(sorted(viable));trans={v for q in viable for v in back[k-1][q]};actions.append(sorted({m for _,m in trans}));viable={p for p,_ in trans}
    assert viable=={start}
    return dict(status='conditional',min_exceptions=score[0],min_contacts=score[1],path_count=count,positions=positions[::-1],move_options=actions[::-1])


def audit(timeline,mismatches,wall,bound):
    cases=[];local=[];prev=None;mode='unknown'
    for c in timeline:
        if c['source']!='ack_prediction':mode=life(c['body'])
        elif prev and c['xyz'][:2]!=prev['xyz'][:2]:
            a=wall.at(c['xyz'],c['index']);recent=wall.recent(c['xyz'],c['index'],bound) if bound else []
            if a:local.append(dict(index=c['index'],time_ms=c['time_ms'],life=mode,xyz=c['xyz'],walls=[r['serial'] for r in a],same_z=[r['serial'] for r in a if r['xyz']==tuple(c['xyz'])],recent_same_z=[r['serial'] for r in recent if r['xyz']==tuple(c['xyz'])]))
        prev=c
    for r in mismatches:
        if r['kind'] not in ('unexplained_xy_disagreement','displacement_exceeds_command_count'):continue
        s,e=r['start'],r['end'];cmd=[q for q in timeline if s['index']<q['index']<e['index'] and q['source']=='ack_prediction'];assert len(cmd)==r['commands']
        present={c['index']:{xy for xy in wall.byxy if wall.at(xy,c['index'])} for c in cmd}
        recent={c['index']:{xy for xy in present[c['index']] if wall.recent(xy,c['index'],bound)} for c in cmd} if bound else {}
        variants={'unweighted':solve(s['xyz'],s['direction'],cmd,e['xyz'],{}),'packet_present_soft':solve(s['xyz'],s['direction'],cmd,e['xyz'],present),'packet_present_hard':solve(s['xyz'],s['direction'],cmd,e['xyz'],present,hard=True)}
        if bound:variants.update(age_filtered_soft=solve(s['xyz'],s['direction'],cmd,e['xyz'],recent),age_filtered_hard=solve(s['xyz'],s['direction'],cmd,e['xyz'],recent,hard=True))
        cases.append(dict(start=s,end=e,commands=len(cmd),command_indices=[c['index'] for c in cmd],life=life(s['body']),variants=variants))
    return cases,local


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ('bootstrap','feed','v85','out'):p.add_argument(k,type=Path)
    a=p.parse_args();load=lambda p:json.loads(p.read_bytes());b=load(a.bootstrap);f=load(a.feed)
    if hashlib.sha256(a.bootstrap.read_bytes()).hexdigest()!=f['bootstrap_sha256'] or load(a.v85/'report.json')['recording_sha256']!=b['recording_sha256']:raise ValueError('input mismatch')
    w=WallIndex(b,f);bound=w.calibrate();counts,remote=remote_contacts(b,f,w,bound);cases,local=audit(load(a.v85/'position_timeline.json'),load(a.v85/'mismatches.json'),w,bound)
    summary=dict(recording_sha256=b['recording_sha256'],feed_sha256=hashlib.sha256(a.feed.read_bytes()).hexdigest(),wall_lifecycles=len(w.rows),end_reasons=dict(collections.Counter(r['end_reason'] or 'unclosed' for r in w.rows)),snapshot_unknown_age=sum(r['start_ms'] is None for r in w.rows),calibrated_age_ms=bound,remote_counts=counts,local_candidate_contacts=len(local),local_candidate_same_z=sum(bool(r['same_z']) for r in local),local_candidate_recent_same_z=sum(bool(r['recent_same_z']) for r in local),cases=[{k:v for k,v in c.items() if k!='variants'}|dict(variants={name:{k:v for k,v in v.items() if k not in ('positions','move_options')} for name,v in c['variants'].items()}) for c in cases],limitations=['XY occupancy penalties ignore elevation and actual collision flags; no proof of collision or movement timing.','Age filter is recording-specific and unknown snapshot ages are excluded, not presumed expired.','Packet presence is observed client visibility, not continuous server existence. No field graphics other than uncolored ground Wall of Stone are classified.','Local contacts are predictions, not ground truth; remote adjacent positions are observed endpoints, not exact movement times. No playback changes.'])
    a.out.mkdir(parents=True,exist_ok=True)
    for name,data in [('report',summary),('wall_lifecycles',w.rows),('remote_contacts',remote),('local_candidate_contacts',local),('conditional_paths',cases)]:write(a.out/(name+'.json'),data)
    print(json.dumps(summary,indent=2))
if __name__=='__main__':main()

"""Audit remote mobile range lifecycles, independently of live-client eviction.
Diagnostic only: no packet changes, removal deltas or universal visibility radius.
Use exact local anchors and endpoint/facing-compatible turn-first paths; the
latter are conditional, not independently verified historical coordinates.
"""
import argparse, collections, hashlib, json
from pathlib import Path
from rpv_inspector import inspect, parse_events
from rpv_portable_movement_v129 import extract
from rpv_ack_fallback_v134 import audit_local
from rpv_movement_reconstruction_v71 import position
from offline_rpv import read_snapshot


def distance(a,b):
    return max(abs(a[0]-b[0]),abs(a[1]-b[1]))


def analyze(player, initial, local, events, *, radius=32, target_ms=None):
    """Track conditional stale epochs. Only fresh coordinate packet revives an
    epoch; name/vitals/animation/equipment do not. Explicit deletion wins.
    A far observation is evidence, not a proof of disappearance; no age timer.
    radius is a conservative *diagnostic* threshold, not client update range.
    """
    if radius < 1: raise ValueError('positive diagnostic radius required')
    paths={r['index']:r for r in audit_local(local)['rows']}
    anchors={r['index']:r for r in local if r['source']!='ack_prediction'}
    xy=tuple(local[0]['xyz'][:2]); quality='recorded'; counts=collections.Counter()
    live={s:dict(xyz=list(q),last_index=-1,last_ms=0,far=None) for s,q in initial.items() if s!=player}
    hist=collections.Counter(); candidates=[]; reentries=[]; explicit=[]; target=None
    last=(-1,-1)
    for e in events:
        i,t,op=e['index'],e['time_ms'],e['packet_id']
        if i<=last[0] or t<last[1]:raise ValueError('out of order events')
        last=(i,t)
        # Capture the state at the requested time, not at the next event.
        if target_ms is not None and target is None and t>target_ms:
            target=snapshot(live,xy,quality,target_ms)
        if i in anchors:
            xy=tuple(anchors[i]['xyz'][:2]);quality='recorded'
        elif i in paths:
            r=paths[i];xy=tuple(r['after_xy']);quality='conditional' if r.get('endpoint_compatible') else 'unresolved'
        if op==0x1d:
            s=e.get('serial');old=live.pop(s,None)
            if old and old['far'] is not None:explicit.append(dict(serial=s,index=i,time_ms=t,prior_far=old['far']))
        if op in (0x20,0x77,0x78) and e.get('serial')!=player:
            s=e['serial'];q=e['xyz']; old=live.get(s)
            if quality!='unresolved':hist[(quality,op,distance(xy,q))]+=1
            if old and old['far'] is not None:
                reentries.append(dict(serial=s,index=i,time_ms=t,packet_id=op,xyz=q,prior_far=old['far'],local_quality=quality,distance=distance(xy,q)))
            live[s]=dict(xyz=q,last_index=i,last_ms=t,far=None)
        if quality=='unresolved':continue
        if i in paths or i in anchors:
            for s,r in live.items():
                d=distance(xy,r['xyz'])
                if d>=radius and r['far'] is None:
                    mark=dict(index=i,time_ms=t,distance=d,local_xy=list(xy),local_quality=quality,last_position_index=r['last_index'],last_position_ms=r['last_ms'],xyz=r['xyz'])
                    r['far']=mark; candidates.append(dict(serial=s,**mark));counts[quality]+=1
    if target_ms is not None and target is None:target=snapshot(live,xy,quality,target_ms)
    return dict(radius=radius,counts=dict(counts),remote_distance_histogram=[dict(local_quality=q,packet_id=op,distance=d,count=n) for (q,op,d),n in sorted(hist.items())],eligible_far_epochs=candidates,fresh_position_after_far=reentries,explicit_removal_after_far=explicit,target=target,remaining_far_epochs=sum(r['far'] is not None for r in live.values()),limits=['Candidate local paths are not ground truth.','Remote positions are last-known; remote movement out of range is not observed.','A new coordinate packet ends a candidate stale epoch; no actual hiding/removal is performed.','Threshold is a diagnostic margin, not a portable or inferred client visibility setting.'])


def snapshot(live,xy,quality,t):
    nearby=[]
    for s,r in live.items():
        d=distance(xy,r['xyz'])
        if d<=18:nearby.append(dict(serial=s,xyz=r['xyz'],distance=d,last_position_ms=r['last_ms'],age_ms=t-r['last_ms'],prior_far=r['far']))
    return dict(time_ms=t,local_xy=list(xy),local_quality=quality,nearby_last_known=sorted(nearby,key=lambda r:r['age_ms'],reverse=True))


def audit(path, radius=32,target_ms=None):
    info=inspect(path);local,*_,player=extract(info);p,mobiles,_=read_snapshot(info['world']);assert p==player
    stream=parse_events(info);ev=[]
    for i,e in enumerate(stream['events']):
        b=info['raw'][e['raw_offset']:e['raw_offset']+e['packet_size']];op=b[0];row=dict(index=i,time_ms=e['time_ms'],packet_id=op)
        if op in (0x20,0x77,0x78):
            s,q,_,_=position(b);row.update(serial=s,xyz=list(q))
        elif op==0x1d:row['serial']=int.from_bytes(b[1:5],'big')
        ev.append(row)
    report=analyze(player,{s:(m.x,m.y,m.z) for s,m in mobiles.items()},local,ev,radius=radius,target_ms=target_ms)
    report.update(recording_sha256=hashlib.sha256(Path(path).read_bytes()).hexdigest(),packet_events=len(ev),player=player)
    return report

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('rpv',type=Path);p.add_argument('output',type=Path);p.add_argument('--radius',type=int,default=32);p.add_argument('--target-ms',type=int);a=p.parse_args();r=audit(a.rpv,a.radius,a.target_ms);a.output.write_text(json.dumps(r,indent=2)+'\n');print(json.dumps({k:r[k] for k in ('packet_events','counts','remaining_far_epochs','target')},indent=2))

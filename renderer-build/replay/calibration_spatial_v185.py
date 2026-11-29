"""Read-only RPV spatial evidence audit; does not reconstruct a route.
Range is a hypothesis, calibrated on exact checkpoint intervals. Packet batches
are grouped by recorded millisecond; the final pose in the batch is a proxy,
not a guaranteed server pose. Only direction-consistent strips are counted.
"""
import argparse, csv, json
from pathlib import Path
from itertools import groupby
from collections import Counter
import calibration_rpv_reader_v185 as r
from calibration_shadow_v185 import Pose,anchor

def item_xy(b):
    if b[0]!=0x1a or len(b)<14: return None
    serial=int.from_bytes(b[3:7],'big'); art=int.from_bytes(b[7:9],'big')
    i=9+2*bool(serial&0x80000000)+bool(art&0x8000)
    if len(b)<i+5: return None
    x=int.from_bytes(b[i:i+2],'big')&0x7fff
    y=int.from_bytes(b[i+2:i+4],'big')&0x3fff
    return (x,y) if x and y else None

def strips(points,axis,min_points=5):
    groups={}
    for p in set(points): groups.setdefault(p[axis],set()).add(p[1-axis])
    # A single dominant line, not a dense resync rectangle or ambiguous parallel strips.
    if not groups:return None
    ordered=sorted(((len(v),k) for k,v in groups.items()),reverse=True)
    n,k=ordered[0]
    if n<min_points or (len(ordered)>1 and ordered[1][0]>=n/2):return None
    return k,n

def audit(path,radius=18,*,info=None,parsed=None):
    d=info if info is not None else r.inspect(path);parsed=parsed if parsed is not None else r.parse_events(d)
    if not d['md5_valid'] or not parsed['complete']: raise ValueError('Incomplete or invalid recording')
    s=r.parse_world_snapshot(d);p=s['player_start'];serial=int(p['serial'],16);pose=Pose(p['x'],p['y'],p['direction']); rows=[];bounds=[];anchors=[];interval=0
    for t,g in groupby(parsed['events'],lambda e:e['time_ms']):
        old=pose.x,pose.y; moves=[]; pts=[]; aa=[]
        for e in g:
            b=d['raw'][e['raw_offset']:e['raw_offset']+e['packet_size']]
            if b[0]==0x97: moves.append(pose.command(b[1]));continue
            a=anchor(b,serial,pose.facing)
            if a:
                anchors.append(dict(interval=interval,t_ms=t,nominal=[pose.x,pose.y],recorded=list(a[:2]),residual=[a[0]-pose.x,a[1]-pose.y]));pose=Pose(*a);interval+=1;aa.append(a);continue
            if b[0]==0x1a:
                q=item_xy(b)
                if q:pts.append(q)
        if aa:continue
        if pts:
            xx,yy=zip(*pts);bounds.append(dict(t_ms=t,interval=interval,nominal_x=pose.x,nominal_y=pose.y,commands=len(moves),items=len(pts),min_x=min(xx),max_x=max(xx),min_y=min(yy),max_y=max(yy)))
        if len(moves)!=1 or not moves[0]:continue
        for axis,(before,after) in enumerate(zip(old,(pose.x,pose.y))):
            sign=after-before
            if abs(sign)!=1:continue
            strip=strips(pts,axis)
            if strip is None:continue
            edge,n=strip
            if (edge-after)*sign<10:continue # reject unrelated local item lines; broad threshold only
            rows.append(dict(interval=interval,t_ms=t,axis='xy'[axis],side=('E' if sign>0 else 'W') if axis==0 else ('S' if sign>0 else 'N'),edge=edge,distinct_tiles=n,nominal=after,inferred=edge-sign*radius,offset=edge-sign*radius-after,observed_distance=edge-after))
    return dict(recording=Path(path).name,event_count=len(parsed['events']),radius_hypothesis=radius,rows=rows,batches=bounds,anchors=anchors)

def summarize(a):
    for name,fn in [('opening through 21.5s',lambda z:z['t_ms']<=21500),('late opening 21.5-24.614s',lambda z:21500<z['t_ms']<24614),('after correction 24.614-30.609s',lambda z:24614<z['t_ms']<30609),('all',lambda z:True)]:
        rr=[z for z in a['rows'] if fn(z)]
        print(name,len(rr),{side:dict(Counter(z['offset'] for z in rr if z['side']==side)) for side in 'WENS'})
    exact={z['interval'] for z in a['anchors'] if z['residual']==[0,0]}
    rr=[z for z in a['rows'] if z['interval'] in exact];print('exact-ending intervals',len(rr),Counter(z['offset'] for z in rr).most_common(10))

if __name__=='__main__':
    ap=argparse.ArgumentParser();ap.add_argument('rpvs',nargs='+');ap.add_argument('--out',default='.');args=ap.parse_args();out=Path(args.out);out.mkdir(exist_ok=True,parents=True)
    for i,p in enumerate(args.rpvs,1):
        a=audit(p); print(a['recording']);summarize(a)
        for key in ('rows','batches','anchors'):
            vals=a[key]
            if vals:
                with (out/f'{key}_{i}.csv').open('w',newline='') as f:
                    w=csv.DictWriter(f,fieldnames=vals[0]);w.writeheader();w.writerows(vals)
        (out/f'audit_{i}.json').write_text(json.dumps(a,indent=2)+'\n')

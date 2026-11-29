"""Read-only repeated stationary item evidence for mid-recording drift.
No playback changes. Control sets exclude the target interval; single-item
observations are weaker than a multi-tile strip. Exact ending anchors are
not proof of accuracy throughout the interval.
"""
from collections import defaultdict, Counter
from itertools import groupby
from pathlib import Path
import json,argparse
from calibration_v185 import parse_profile
import calibration_rpv_reader_v185 as reader
from calibration_shadow_v185 import Pose,anchor
from calibration_spatial_v185 import item_xy,audit


def collect(info,parsed):
    p=reader.parse_world_snapshot(info)['player_start']; serial=int(p['serial'],16)
    pose=Pose(p['x'],p['y'],p['direction']); interval=0; observations=[]; anchors=[]; commands=[]
    for t,g in groupby(enumerate(parsed['events']),lambda pair:pair[1]['time_ms']):
        old=(pose.x,pose.y); steps=[]; items=set(); has_anchor=False
        for index,e in g:
            b=info['raw'][e['raw_offset']:e['raw_offset']+e['packet_size']]
            if b[0]==0x97:
                pre=(pose.x,pose.y,pose.facing); stepped=pose.command(b[1]);steps.append(stepped)
                commands.append(dict(interval=interval,t_ms=t,index=index,pre=pre,post=(pose.x,pose.y,pose.facing),direction=b[1],stepped=stepped))
            elif (a:=anchor(b,serial,pose.facing)) is not None:
                anchors.append(dict(interval=interval,t_ms=t,index=index,op=hex(b[0]),nominal=(pose.x,pose.y),recorded=a[:2],residual=(a[0]-pose.x,a[1]-pose.y)))
                interval+=1;pose=Pose(*a);has_anchor=True
            elif b[0]==0x1a and (pt:=item_xy(b)):
                items.add((int.from_bytes(b[3:7],'big')&0x7fffffff,*pt,int.from_bytes(b[7:9],'big')&0x7fff))
        if has_anchor or steps!=[True]:continue
        for ax,(before,after) in enumerate(zip(old,(pose.x,pose.y))):
            sign=after-before
            if abs(sign)!=1:continue
            perpendicular=(pose.y,pose.x)[ax]
            for item in sorted(items):
                distance=item[1+ax]-after; cross=item[2-ax]-perpendicular
                if not 12<=distance*sign<=24 or abs(cross)>14:continue
                observations.append(dict(interval=interval,t_ms=t,axis='xy'[ax],side=('E' if sign>0 else 'W') if ax==0 else ('S' if sign>0 else 'N'),item=item,offset=distance-sign*18,nominal=after,inferred=item[1+ax]-sign*18,perpendicular_distance=cross))
    return observations,anchors,commands


def evaluate(observations,anchors):
    exact={a['interval'] for a in anchors if a['residual']==(0,0) and a['interval']!=0}
    training=defaultdict(set)
    for o in observations:
        if o['interval'] in exact and o['offset']==0:
            training[(o['item'],o['side'])].add(o['interval'])
    selected=[]
    for o in observations:
        count=len(training[(o['item'],o['side'])]-{o['interval']})
        if count>=2:selected.append(dict(o,independent_control_intervals=count))
    return selected,exact


def summarize(source):
    info=reader.inspect(source); length,parsed=parse_profile(info)
    if not info['md5_valid']:raise ValueError('Invalid checksum')
    obs,anchors,commands=collect(info,parsed);selected,exact=evaluate(obs,anchors)
    # A batch votes once per axis only if all selected landmarks agree.
    grouped=defaultdict(list)
    for o in selected:grouped[(o['interval'],o['t_ms'],o['axis'],o['side'])].append(o)
    votes=[];ambiguous=0
    for (i,t,axis,side),items in grouped.items():
        offsets={o['offset'] for o in items}
        if len(offsets)!=1:ambiguous+=1;continue
        votes.append(dict(interval=i,t_ms=t,axis=axis,side=side,offset=next(iter(offsets)),items=len(items),nominal=items[0]['nominal'],inferred=items[0]['inferred'],landmarks=[dict(serial=hex(o['item'][0]),xy=o['item'][1:3],art=hex(o['item'][3]),controls=o['independent_control_intervals']) for o in items]))
    controls=[v for v in votes if v['interval'] in exact]
    base=audit(source,info=info,parsed=parsed)
    candidates=[]
    for i in sorted({r['interval'] for r in base['rows'] if r['offset'] and r['interval']!=0}):
        vs=[v for v in votes if v['interval']==i]; aa=next(a for a in anchors if a['interval']==i)
        candidates.append(dict(interval=i,start=next((a for a in anchors if a['interval']==i-1),None),end=aa,baseline_strips=[r for r in base['rows'] if r['interval']==i],landmark_votes=vs,movement_commands=[c for c in commands if c['interval']==i]))
    return dict(recording=Path(source).name,packet_count=len(parsed['events']),clock_valid=parsed['total_ms']<=info['duration_ms'],control_votes=len(controls),control_matches=sum(v['offset']==0 for v in controls),control_offsets=dict(Counter(v['offset'] for v in controls)),ambiguous_votes=ambiguous,candidates=candidates,clock_anomalies=[dict(index=i,raw_delay=e['delay_ms'],signed_delta=e['delay_ms']-2**32,raw_time=e['time_ms']) for i,e in enumerate(parsed['events']) if e['delay_ms']>=2**31])

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('files',nargs='+',type=Path);p.add_argument('--out',type=Path,required=True);a=p.parse_args();results=[summarize(f) for f in a.files];a.out.write_text(json.dumps(results,indent=2)+'\n');
    for r in results:
        print(r['recording'],r['control_matches'],r['control_votes'],r['control_offsets']);
        for c in r['candidates']:
            print(' interval',c['interval'],c['end']['residual'],[(v['t_ms'],v['side'],v['offset'],v['items']) for v in c['landmark_votes']]);

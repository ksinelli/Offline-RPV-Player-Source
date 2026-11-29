"""Read-only evidence audit of player-linked effects, using original packet order.
Coordinates are observations, not authoritative movement commands. Negative clock
fields are reported; unsigned times remain unchanged and no RPV is written.
"""
import argparse,json,sys
from pathlib import Path
from collections import Counter
from calibration_v185 import parse_profile
import calibration_rpv_reader_v185 as reader
from calibration_shadow_v185 import Pose,anchor,OFFSETS

def effect_points(b,serial):
    if len(b)<22 or b[0] not in (0x70,0xc0,0xc7):return []
    typ=b[1]; source=int.from_bytes(b[2:6],'big'); target=int.from_bytes(b[6:10],'big')
    def xyz(i):return [int.from_bytes(b[i:i+2],'big'),int.from_bytes(b[i+2:i+4],'big'),int.from_bytes(b[i+4:i+5],'big',signed=True)]
    if typ==0:
        if source==serial and target==serial and xyz(12)!=xyz(17):return []
        return [('moving',xyz(12 if source==serial else 17))] if serial in (source,target) else []
    if typ in (1,3) and source==serial and xyz(12)==xyz(17):return [('attached',xyz(12))]
    return []

def audit(f):
    d=reader.inspect(f);_,p=parse_profile(d);assert d['md5_valid'] and p['complete']
    s=reader.parse_world_snapshot(d)['player_start']; serial=int(s['serial'],16); pose=Pose(s['x'],s['y'],s['direction']); interval=0; rows=[]; anchors=[]; cmds=[]; last_motion=-1_000_000; anomalies=[]
    for i,e in enumerate(p['events']):
        t=e['time_ms'];b=d['raw'][e['raw_offset']:e['raw_offset']+e['packet_size']]
        if e['delay_ms']>=2**31:anomalies.append({'index':i,'unsigned_ms':e['delay_ms'],'signed_ms':e['delay_ms']-2**32,'previous_ms':t-e['delay_ms'],'signed_clock_ms':t-2**32})
        if b[0]==0x97:
            stepped=pose.command(b[1]);last_motion=t;cmds.append(dict(index=i,t_ms=t,interval=interval,direction=b[1],stepped=stepped));continue
        a=anchor(b,serial,pose.facing)
        if a is not None:
            anchors.append(dict(index=i,t_ms=t,interval=interval,op=hex(b[0]),residual=[a[0]-pose.x,a[1]-pose.y]));pose=Pose(*a);interval+=1;last_motion=t;continue
        for typ,pt in effect_points(b,serial):
            if not all(pt[:2]):continue
            rows.append(dict(index=i,t_ms=t,interval=interval,kind=typ,op=hex(b[0]),art=hex(int.from_bytes(b[10:12],'big')),recorded=pt,nominal=[pose.x,pose.y],residual=[pt[0]-pose.x,pt[1]-pose.y],since_last_movement_ms=t-last_motion))
    exact={a['interval'] for a in anchors if a['residual']==[0,0] and a['interval']!=0}; controls=[r for r in rows if r['interval'] in exact]; stats={}
    for n in (0,100,200,300,500):
        c=[r for r in controls if r['since_last_movement_ms']>=n];stats[str(n)]={'total':len(c),'exact':sum(r['residual']==[0,0] for r in c)}
    return dict(recording=f.name,packets=len(p['events']),header_ms=d['duration_ms'],unsigned_end_ms=p['total_ms'],signed_delta_end_ms=p['total_ms']-2**32*len(anomalies),clock_anomalies=anomalies,control_stats=stats,rows=rows,anchors=anchors,commands=cmds)
if __name__=='__main__':
    ap=argparse.ArgumentParser();ap.add_argument('files',nargs='+',type=Path);ap.add_argument('--out',type=Path,required=True);a=ap.parse_args();out=[audit(f) for f in a.files];a.out.write_text(json.dumps(out,indent=2)+'\n');
    for x in out:print(x['recording'],len(x['rows']),x['control_stats'],x['clock_anomalies'])

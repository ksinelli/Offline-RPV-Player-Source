"""Lossless death/corpse audit and conservative transient death pose overlay.
Never change persistent world deltas; historical appearance snapshots are not live items.
"""
import argparse, copy, hashlib, json, struct
from pathlib import Path
from collections import Counter
from rpv_inspector import inspect, parse_events

KEYS={'recorded_death','recorded_corpse_equipment','death_presentation'}
LIVING={400,401}
def decode(raw):
    if raw and raw[0]==0xaf and len(raw)==13:
        serial,corpse,running=struct.unpack('>III',raw[1:]);return dict(serial=serial,corpse_serial=corpse,running=running,raw_hex=raw.hex())
    if raw and raw[0]==0x89 and len(raw)>=8 and int.from_bytes(raw[1:3],'big')==len(raw) and (len(raw)-8)%5==0 and raw[-1]==0:
        rows=[dict(wire_layer=raw[j],layer=raw[j]-1,serial=int.from_bytes(raw[j+1:j+5],'big')) for j in range(7,len(raw)-1,5)]
        if any(not 1<=r['wire_layer']<=30 or not 0x40000000<=r['serial']<0x80000000 for r in rows) or len({r['layer'] for r in rows})!=len(rows) or len({r['serial'] for r in rows})!=len(rows):raise ValueError('Invalid or duplicate corpse equipment')
        return dict(corpse_serial=int.from_bytes(raw[3:7],'big'),layers=rows,raw_hex=raw.hex())
    raise ValueError('Invalid death/corpse packet')

def bind(clip,boot,info,parsed):
    if not info['md5_valid'] or not parsed['complete'] or parsed['error']:raise ValueError('Invalid recording')
    events=clip['events']; first=clip['initial_packet_index']; raw_events=parsed['events']; player=boot['world']['player_serial']
    if len(events)!=len(raw_events)-first or clip['end_ms']!=info['duration_ms']:raise ValueError('Length mismatch')
    active={a['serial']:a for a in boot['world']['items']}; history={s:(first-1,a) for s,a in active.items()}; mobs={a['serial']:a for a in boot['world']['mobiles']}
    last_use={a['serial']:e['index'] for e in events for a in e['items_upsert']}; last_delete={s:e['index'] for e in events for s in e['items_remove']}
    corpses={}; deaths={}; records=[]; death_records=[]; previews=[]
    for e in events:
        n=e['index']; r=raw_events[n]; b=info['raw'][r['raw_offset']:r['raw_offset']+r['packet_size']]
        if (r['time_ms'],b[0])!=(e['time_ms'],e.get('recorded_packet_id',e['packet_id'])) or KEYS & e.keys():raise ValueError('Packet mismatch or enriched')
        # Capture removals before applying the persistent delta.
        for cs in e['items_remove']:
            rec=corpses.pop(cs,None); death=deaths.pop(cs,None)
            if rec is None:continue
            rec['removed_index']=n;rec['lifetime_after_equipment_ms']=e['time_ms']-rec['time_ms']
            if death is None:continue
            s=death['serial']; owner=mobs.get(s); rows=rec['appearance']; corpse=rec['corpse']; reasons=[]
            if s==player or s not in e['mobiles_remove'] or owner is None or owner['body'] not in LIVING:reasons.append('no existing conservative living-mobile removal')
            if corpse is None or corpse['amount'] not in LIVING or owner is None or owner['body']!=corpse['amount']:reasons.append('body mismatch')
            if not 0<=e['time_ms']-death['time_ms']<=100:reasons.append('not immediate corpse deletion')
            if not rows or len(rows)!=len(rec['layers']) or any(a['item']['parent']!=s or a['item']['serial'] in active or last_use.get(a['item']['serial'],-1)>=n or last_delete.get(a['item']['serial'],-1)>=n for a in rows):reasons.append('equipment missing, active, wrong owner or later reused')
            if any(m['serial']==s for m in e['mobiles_upsert']):reasons.append('same packet refresh')
            if reasons:death['preview_skip']=reasons;continue
            pose=dict(serial=s,corpse_serial=cs,source_death_index=death['index'],source_equipment_index=rec['index'],body=corpse['amount'],x=corpse['x'],y=corpse['y'],z=corpse['z'],hue=corpse['hue'],direction=corpse['direction']&7,running=death['running'],equipment=rows)
            if 'death_presentation' in e:raise ValueError('Multiple simultaneous candidates unsupported')
            e['death_presentation']=copy.deepcopy(pose);previews.append(dict(index=n,time_ms=e['time_ms'],**pose));death['preview_index']=n
        for s in e['items_remove']:active.pop(s,None)
        for s in e['mobiles_remove']:mobs.pop(s,None)
        for a in e['items_upsert']:active[a['serial']]=a;history[a['serial']]=(n,a)
        for a in e['mobiles_upsert']:mobs[a['serial']]=a
        if b[0]==0x89:
            d=decode(b);e['recorded_corpse_equipment']=d;cs=d['corpse_serial'];corpse=active.get(cs);rows=[]
            for row in d['layers']:
                old=history.get(row['serial']);
                if old and old[1]['layer']==row['layer']:rows.append(dict(source_index=old[0],item=copy.deepcopy(old[1]),active=row['serial'] in active))
            rec=dict(index=n,time_ms=e['time_ms'],**d,corpse=copy.deepcopy(corpse) if corpse and corpse['art']==0x2006 and corpse['parent']==0 else None,appearance=rows)
            records.append(rec);corpses[cs]=rec
        elif b[0]==0xaf:
            d=decode(b);e['recorded_death']=d;rec=dict(index=n,time_ms=e['time_ms'],**d);death_records.append(rec);deaths[d['corpse_serial']]=rec
    return dict(corpse_equipment=records,deaths=death_records,previews=previews)

def verify(base,clip,manifest):
    if {k:v for k,v in base.items() if k!='events'}!={k:v for k,v in clip.items() if k!='events'} or len(base['events'])!=len(clip['events']):raise ValueError('Clip mismatch')
    poses=[]
    for a,b in zip(base['events'],clip['events']):
        if a!={k:v for k,v in b.items() if k not in KEYS}:raise ValueError('Existing delta changed')
        op=a.get('recorded_packet_id',a['packet_id'])
        for k,code in [('recorded_death',0xaf),('recorded_corpse_equipment',0x89)]:
            if (k in b)!=(op==code) or k in b and decode(bytes.fromhex(b[k]['raw_hex']))!=b[k]:raise ValueError('Invalid overlay')
        if 'death_presentation' in b:
            p=b['death_presentation'];
            if p['serial'] not in a['mobiles_remove'] or p['corpse_serial'] not in a['items_remove']:raise ValueError('Invalid preview boundary')
            poses.append(dict(index=b['index'],time_ms=b['time_ms'],**p))
    if poses!=manifest['previews']:raise ValueError('Preview mismatch')
    return len(poses)

def main():
    p=argparse.ArgumentParser();p.add_argument('rpv',type=Path);p.add_argument('base',type=Path);p.add_argument('bootstrap',type=Path);p.add_argument('output',type=Path);a=p.parse_args();a.output.mkdir(exist_ok=True,parents=True)
    base=json.loads(a.base.read_bytes());clip=copy.deepcopy(base);boot=json.loads(a.bootstrap.read_bytes());info=inspect(a.rpv);m=bind(clip,boot,info,parse_events(info));verify(base,clip,m)
    out=(json.dumps(clip,separators=(',',':'),sort_keys=True)+'\n').encode();(a.output/'clip_deaths.json').write_bytes(out);(a.output/'death_manifest.json').write_text(json.dumps(m,indent=2)+'\n')
    refs=[a for r in m['corpse_equipment'] for a in r['appearance']];report=dict(packets=len(clip['events']),deaths=len(m['deaths']),corpse_packets=len(m['corpse_equipment']),equipment_refs=sum(len(r['layers']) for r in m['corpse_equipment']),resolved_prior=len(refs),active_at_equipment=sum(a['active'] for a in refs),lifetimes_ms=dict(Counter(r.get('lifetime_after_equipment_ms') for r in m['corpse_equipment'])),native_previews=len(m['previews']),preview_equipment=sum(len(r['equipment']) for r in m['previews']),clip_sha256=hashlib.sha256(out).hexdigest(),base_sha256=hashlib.sha256(a.base.read_bytes()).hexdigest())
    (a.output/'report.json').write_text(json.dumps(report,indent=2)+'\n');print(report)
if __name__=='__main__':main()

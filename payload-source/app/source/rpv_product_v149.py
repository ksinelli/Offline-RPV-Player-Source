"""Native UI and recording-local, evidence-bound correction metadata.
No changes to source RPV bytes, event identity, packet times, or movement.
"""
import bisect, hashlib, json
from pathlib import Path

BLOOD_SHA='651865e00f2ee040e8d16b0c21561df20ec459c80f6ea10184f0d8762a976e72'
# Confirmed unobstructed in user's visual reference 05:44.184. Do not erase the
# initial objects, infer earlier gate-opening times, or change other recordings.
GATES={0x4031b79f:(5943,451,22,0x242,0x89f),0x4015e890:(5943,452,22,0x242,0x89f),0x4031b7d4:(5959,443,22,0x242,0x972),0x4031b7d2:(5959,444,22,0x242,0x972)}
VERIFIED_MS=344184

def correct_confirmed_gates(clip, recording_sha):
    if recording_sha!=BLOOD_SHA:return []
    events=clip['events']; times=[e['time_ms'] for e in events]
    # Use last packet at or before the confirmed screenshot time. No fabricated
    # packet or change to timing; cannot establish when the gate actually opened.
    target=bisect.bisect_right(times,VERIFIED_MS)-1
    if target<0 or target+1>=len(events):return []
    active={};future=set();living=set()
    for i,e in enumerate(events):
        for s in e['items_remove']:
            if s in GATES:
                if i<=target:active.pop(s,None)
                else:future.add(s)
        for it in e['items_upsert']:
            s=it['serial']
            if s not in GATES:continue
            if i>target:future.add(s)
            else:active[s]=tuple(it[k] for k in ('x','y','z','art','hue')) if it['parent']==0 else None
        if i>target and e['packet_id'] in (0x77,0x78,0x20):
            for m in e['mobiles_upsert']:
                if m['body'] in (400,401):living.add((m['x'],m['y'],m['z']))
    if any(active.get(s)!=d or s in future or d[:3] not in living for s,d in GATES.items()):return []
    event=events[target];event['items_remove'].extend(sorted(GATES))
    return [dict(serial=s,xyz=list(d[:3]),art=d[3],hue=d[4],presentation_retirement_index=event['index'],time_ms=event['time_ms'],confirmed_ms=VERIFIED_MS) for s,d in sorted(GATES.items())]

def add_recorded_stats(clip, player):
    count=0; unique=set()
    for e in clip['events']:
        r=e.get('recorded_status')
        if not r or r['serial']!=player or not 1<=r['status_type']<=6:continue
        raw=bytes.fromhex(r['raw_hex'])
        if len(raw)<58 or raw[0]!=0x11 or int.from_bytes(raw[1:3],'big')!=len(raw) or int.from_bytes(raw[3:7],'big')!=player or raw[42]!=r['status_type']:raise ValueError('Recorded status identity mismatch')
        vals=tuple(int.from_bytes(raw[o:o+2],'big') for o in (44,46,48)); unique.add(vals)
        r.update(zip(('strength','dexterity','intelligence'),vals));count+=1
    return dict(recorded_updates=count,distinct_values=[list(v) for v in sorted(unique)])

def prepare(path,out,progress=print):
    from rpv_open_v148 import prepare as original
    from rpv_inspector import inspect,parse_world_snapshot
    from rpv_classicuo_full_v148 import MAX_CLIP_BYTES
    from rpv_classicuo_feed_v55 import encode_line
    out=Path(out);path=Path(path)
    report=original(path,out,progress)
    info=inspect(path);snap=parse_world_snapshot(info)
    if hashlib.sha256(path.read_bytes()).hexdigest()!=report['recording_sha256']:raise ValueError('Original RPV changed during preparation')
    report['initial_stats']=snap['player_start_stats']
    raw=(out/'clip.json').read_bytes()
    if hashlib.sha256(raw).hexdigest()!=report['clip_sha256']:raise ValueError('Clip changed during preparation')
    c=json.loads(raw);del raw
    report['features']['native_stats']=add_recorded_stats(c,int(snap['player_start']['serial'],16))
    report['features']['confirmed_gate_retirements']=correct_confirmed_gates(c,report['recording_sha256'])
    encoded=encode_line(c)
    if len(encoded)>MAX_CLIP_BYTES:raise ValueError('Prepared feed exceeds native limit.')
    (out/'clip.json').write_bytes(encoded);report['clip_sha256']=hashlib.sha256(encoded).hexdigest()
    report['product_version']=149
    (out/'prepared.json').write_bytes(encode_line(report))
    progress('Native stats and classic skills available; playback indexed on load.')
    return report

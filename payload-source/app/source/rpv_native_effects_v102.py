"""Lossless graphical-effect overlay for a sound-enriched replay clip."""
import argparse, hashlib, json, struct
from collections import Counter
from pathlib import Path
from rpv_inspector import inspect, parse_events

OPCODES={0x70:28,0xC0:36,0xC7:49}

def decode(raw):
    if not raw or OPCODES.get(raw[0]) != len(raw): raise ValueError('Invalid graphical effect packet length')
    vals=struct.unpack('>BIIHHHbHHbBBHBB',raw[1:28])
    keys='kind source_serial target_serial graphic source_x source_y source_z target_x target_y target_z speed duration reserved fixed_direction explodes'.split()
    e=dict(zip(keys,vals))
    e['hue'],e['render_mode']=struct.unpack('>II',raw[28:36]) if raw[0]!=0x70 else (0,0)
    e['raw_hex']=raw.hex()
    # Native API has no particle support. Keep unsupported packets without pretending to render them.
    e['native_supported']=raw[0]!=0xC7 and e['kind'] in (0,1,2,3) and (e['kind']==1 or e['graphic']!=0) and e['hue']<=65535
    return e

def bind(clip, info, parsed):
    if not info['md5_valid'] or not parsed['complete'] or parsed['error']: raise ValueError('Invalid recording')
    events=parsed['events']; first=clip['initial_packet_index']
    if len(events)-first!=len(clip['events']) or info['duration_ms']!=clip['end_ms']: raise ValueError('Length mismatch')
    result=[]
    for i,e in enumerate(clip['events'],first):
        rec=events[i];start=rec['raw_offset'];raw=info['raw'][start:start+rec['packet_size']]
        if (i,rec['time_ms'],raw[0])!=(e['index'],e['time_ms'],e.get('recorded_packet_id',e['packet_id'])): raise ValueError('Packet mismatch')
        if 'recorded_effect' in e:raise ValueError('Already enriched')
        if raw[0] in OPCODES:
            e['recorded_effect']=decode(raw)
            result.append(dict(index=i,time_ms=e['time_ms'],**e['recorded_effect']))
    return result

def verify(base,clip,manifest):
    if {k:v for k,v in base.items() if k!='events'}!={k:v for k,v in clip.items() if k!='events'} or len(base['events'])!=len(clip['events']):raise ValueError('Clip metadata mismatch')
    found=[]
    for a,b in zip(base['events'],clip['events']):
        if a!={k:v for k,v in b.items() if k!='recorded_effect'}:raise ValueError('Existing event changed')
        e=b.get('recorded_effect');op=a.get('recorded_packet_id',a['packet_id'])
        if (e is not None)!=(op in OPCODES):raise ValueError('Missing or unexpected effect')
        if e is not None:
            raw=bytes.fromhex(e['raw_hex'])
            if raw[0]!=op or decode(raw)!=e:raise ValueError('Effect metadata mismatch')
            found.append(dict(index=b['index'],time_ms=b['time_ms'],**e))
    if manifest!=found:raise ValueError('Manifest mismatch')
    return len(found)

def main():
    p=argparse.ArgumentParser();p.add_argument('rpv',type=Path);p.add_argument('base',type=Path);p.add_argument('output',type=Path);a=p.parse_args();a.output.mkdir(parents=True,exist_ok=True)
    base_bytes=a.base.read_bytes();base=json.loads(base_bytes);clip=json.loads(base_bytes);info=inspect(a.rpv);manifest=bind(clip,info,parse_events(info));verify(base,clip,manifest)
    out=(json.dumps(clip,separators=(',',':'),sort_keys=True)+'\n').encode();(a.output/'clip_effects.json').write_bytes(out);(a.output/'effect_events.json').write_text(json.dumps(manifest,separators=(',',':'))+'\n')
    report=dict(recording_sha256=hashlib.sha256(a.rpv.read_bytes()).hexdigest(),base_sha256=hashlib.sha256(base_bytes).hexdigest(),clip_sha256=hashlib.sha256(out).hexdigest(),packets=len(clip['events']),effects=len(manifest),supported=sum(e['native_supported'] for e in manifest),kinds=dict(Counter(e['kind'] for e in manifest)),graphics=dict(Counter(e['graphic'] for e in manifest)),sound_events=sum('recorded_sound' in e for e in clip['events']),zero_duration=sum(e['duration']==0 for e in manifest),explodes=sum(bool(e['explodes']) for e in manifest))
    (a.output/'report.json').write_text(json.dumps(report,indent=2)+'\n');print(report)
if __name__=='__main__':main()

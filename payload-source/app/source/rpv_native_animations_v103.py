"""Lossless 0x6E animation overlay; native mode is compatibility, not historical timing."""
import argparse, hashlib, json, struct
from collections import Counter
from pathlib import Path
from rpv_inspector import inspect, parse_events

OPCODE=0x6E

def decode(raw):
    if len(raw)!=14 or raw[0]!=OPCODE: raise ValueError('Invalid legacy animation packet')
    fields=dict(zip('serial action frame_count repeat_count backwards repeat delay'.split(),struct.unpack('>IHHHBBB',raw[1:])))
    fields['raw_hex']=raw.hex()
    # The pinned network handler casts both counts to byte. Do not truncate unsupported values.
    fields['native_supported']=fields['frame_count']<=255 and fields['repeat_count']<=255 and fields['backwards']<=1 and fields['repeat']<=1
    return fields

def bind(clip,info,parsed):
    if not info['md5_valid'] or not parsed['complete'] or parsed['error']: raise ValueError('Invalid recording')
    first=clip['initial_packet_index'];events=parsed['events']
    if len(events)-first!=len(clip['events']) or info['duration_ms']!=clip['end_ms']:raise ValueError('Length mismatch')
    out=[]
    for i,e in enumerate(clip['events'],first):
        r=events[i];start=r['raw_offset'];raw=info['raw'][start:start+r['packet_size']]
        if (i,r['time_ms'],raw[0])!=(e['index'],e['time_ms'],e.get('recorded_packet_id',e['packet_id'])):raise ValueError('Packet mismatch')
        if 'recorded_animation' in e:raise ValueError('Already enriched')
        if raw[0]==OPCODE:
            e['recorded_animation']=decode(raw);out.append(dict(index=i,time_ms=e['time_ms'],**e['recorded_animation']))
    return out

def verify(base,clip,manifest):
    if {k:v for k,v in base.items() if k!='events'}!={k:v for k,v in clip.items() if k!='events'} or len(base['events'])!=len(clip['events']):raise ValueError('Clip metadata mismatch')
    found=[]
    for a,b in zip(base['events'],clip['events']):
        if a!={k:v for k,v in b.items() if k!='recorded_animation'}:raise ValueError('Existing event changed')
        e=b.get('recorded_animation');op=a.get('recorded_packet_id',a['packet_id'])
        if (e is not None)!=(op==OPCODE):raise ValueError('Missing or unexpected animation')
        if e is not None:
            raw=bytes.fromhex(e['raw_hex'])
            if raw[0]!=op or decode(raw)!=e:raise ValueError('Animation metadata mismatch')
            found.append(dict(index=b['index'],time_ms=b['time_ms'],**e))
    if manifest!=found:raise ValueError('Manifest mismatch')
    return len(found)

def audit_targets(clip,bootstrap):
    """Mirror importer order (after delta), not native runtime verification."""
    mobs={m['serial']:m['body'] for m in bootstrap['world']['mobiles']};present=Counter();missing=[];bodies=Counter()
    for e in clip['events']:
        for s in e['mobiles_remove']:mobs.pop(s,None)
        for m in e['mobiles_upsert']:mobs[m['serial']]=m['body']
        if 'recorded_animation' not in e:continue
        a=e['recorded_animation'];s=a['serial']
        if s in mobs:present[s]+=1;bodies[mobs[s]]+=1
        else:missing.append(dict(index=e['index'],time_ms=e['time_ms'],serial=s))
    return dict(present=sum(present.values()),missing=missing,body_counts=dict(bodies),serial_counts=dict(present))

def main():
    p=argparse.ArgumentParser();p.add_argument('rpv',type=Path);p.add_argument('base',type=Path);p.add_argument('bootstrap',type=Path);p.add_argument('output',type=Path);a=p.parse_args();a.output.mkdir(parents=True,exist_ok=True)
    base_bytes=a.base.read_bytes();base=json.loads(base_bytes);clip=json.loads(base_bytes);info=inspect(a.rpv);manifest=bind(clip,info,parse_events(info));verify(base,clip,manifest)
    snap=a.bootstrap.read_bytes()
    if hashlib.sha256(snap).hexdigest()!=clip['bootstrap_sha256']:raise ValueError('Bootstrap mismatch')
    audit=audit_targets(clip,json.loads(snap));out=(json.dumps(clip,separators=(',',':'),sort_keys=True)+'\n').encode();(a.output/'clip_animations.json').write_bytes(out);(a.output/'animation_events.json').write_text(json.dumps(manifest,separators=(',',':'))+'\n')
    report=dict(recording_sha256=hashlib.sha256(a.rpv.read_bytes()).hexdigest(),base_sha256=hashlib.sha256(base_bytes).hexdigest(),clip_sha256=hashlib.sha256(out).hexdigest(),packets=len(clip['events']),animations=len(manifest),supported=sum(e['native_supported'] for e in manifest),serials=len(set(e['serial'] for e in manifest)),local_animations=sum(e['serial']==json.loads(snap)['world']['player_serial'] for e in manifest),actions=dict(Counter(e['action'] for e in manifest)),frame_counts=dict(Counter(e['frame_count'] for e in manifest)),repeat_counts=dict(Counter(e['repeat_count'] for e in manifest)),delays=dict(Counter(e['delay'] for e in manifest)),backward=sum(bool(e['backwards']) for e in manifest),repeating=sum(bool(e['repeat']) for e in manifest),sound_events=sum('recorded_sound' in e for e in clip['events']),effect_events=sum('recorded_effect' in e for e in clip['events']),target_audit=audit)
    (a.output/'report.json').write_text(json.dumps(report,indent=2)+'\n');print(report)
if __name__=='__main__':main()

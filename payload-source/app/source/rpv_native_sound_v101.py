"""Bind exact recorded sound packets to the native XYZ clip; no timing inference."""
from pathlib import Path
from collections import Counter
import argparse, hashlib, json, struct
from rpv_inspector import inspect, parse_events
from uo_sound import SoundBank


def digest(data): return hashlib.sha256(data).hexdigest()


def decode(p):
    if len(p) != 12 or p[0] != 0x54: raise ValueError('Not a 12-byte sound packet')
    flags, sound_id, volume_word, x, y, z = struct.unpack('>BHHHHh', p[1:])
    return dict(flags=flags, sound_id=sound_id, volume_word=volume_word, x=x, y=y, z=z)


def bind(clip, info, parsed):
    if not info['md5_valid'] or not parsed['complete'] or parsed['error']: raise ValueError('Invalid recording')
    events=parsed['events']; first=clip['initial_packet_index']
    if len(events)-first != len(clip['events']) or info['duration_ms'] != clip['end_ms']: raise ValueError('Recording and clip length mismatch')
    sounds=[]
    for i, e in enumerate(clip['events'],first):
        rec=events[i]; start=rec['raw_offset']; raw=info['raw'][start:start+rec['packet_size']]
        if (i, rec['time_ms'], raw[0]) != (e['index'],e['time_ms'],e.get('recorded_packet_id',e['packet_id'])): raise ValueError('Recording and clip packet mismatch')
        if 'recorded_sound' in e: raise ValueError('Already enriched')
        if raw[0]==0x54:
            e['recorded_sound']=decode(raw)
            sounds.append(dict(index=i,time_ms=e['time_ms'],**e['recorded_sound']))
    return sounds


def verify(base, augmented, sounds):
    if {k:v for k,v in base.items() if k!='events'} != {k:v for k,v in augmented.items() if k!='events'} or len(base['events'])!=len(augmented['events']): raise ValueError('Clip metadata mismatch')
    found=[]
    for a,b in zip(base['events'],augmented['events']):
        if a != {k:v for k,v in b.items() if k!='recorded_sound'}: raise ValueError('World delta changed')
        s=b.get('recorded_sound')
        if (s is not None) != (a['packet_id']==84): raise ValueError('Missing or unexpected sound')
        if s is not None: found.append(dict(index=b['index'],time_ms=b['time_ms'],**s))
    if found!=sounds: raise ValueError('Sound manifest mismatch')
    return len(found)


def audit_assets(sounds, root):
    counts=Counter(e['sound_id'] for e in sounds); rows=[]
    with SoundBank(root) as bank:
        for s,n in sorted(counts.items()):
            try:
                v=bank.get(s); rows.append(dict(id=s,events=n,available=v is not None,sample_count=len(v[1])//2 if v else None))
            except (OSError,ValueError,NotImplementedError) as err: rows.append(dict(id=s,events=n,available=False,error=type(err).__name__))
    return rows


def main():
    p=argparse.ArgumentParser();p.add_argument('rpv',type=Path);p.add_argument('base',type=Path);p.add_argument('output',type=Path);p.add_argument('--assets',type=Path);a=p.parse_args()
    a.output.mkdir(parents=True,exist_ok=True)
    original=a.base.read_bytes();base=json.loads(original);clip=json.loads(original)
    info=inspect(a.rpv);sounds=bind(clip,info,parse_events(info));assert verify(base,clip,sounds)==len(sounds)
    encoded=(json.dumps(clip,separators=(',',':'),sort_keys=True)+'\n').encode();(a.output/'clip_sound.json').write_bytes(encoded)
    (a.output/'sound_events.json').write_text(json.dumps(sounds,separators=(',',':'))+'\n')
    assets=audit_assets(sounds,a.assets) if a.assets else []
    report=dict(recording_sha256=digest(a.rpv.read_bytes()),base_sha256=digest(original),clip_sha256=digest(encoded),packets=len(clip['events']),sound_events=len(sounds),unique_ids=len(set(e['sound_id'] for e in sounds)),flags=dict(Counter(e['flags'] for e in sounds)),volume_words=dict(Counter(e['volume_word'] for e in sounds)),asset_rows=assets,available_events=sum(r['events'] for r in assets if r['available']),asset_audit_performed=bool(a.assets),limitations=['Packet trigger timestamps exact, actual callback runs on next game update.','Native playback attenuation and mixer behavior are ClassicUO compatibility behavior, not proven historical.','No audio sample data included.'])
    (a.output/'report.json').write_text(json.dumps(report,indent=2)+'\n');print({k:v for k,v in report.items() if k!='asset_rows'})
if __name__=='__main__':main()

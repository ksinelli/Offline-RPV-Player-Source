"""Prepare a complete native playback feed for the unchanged v65 client.
Every absolute mobile-position packet emits a snapshot, even when the
shadow-world delta is empty. Forced-direction bytes remain untouched.
"""
import argparse
import dataclasses
import hashlib
import json
from pathlib import Path
from rpv_player_core_v53 import ReplaySession
from rpv_classicuo_feed_v55 import encode_line, project_world
from rpv_classicuo_scene_v56 import SCHEMA, SceneProjection, create_delta, affected_entities
from rpv_classicuo_bootstrap_v57 import BOOTSTRAP_SCHEMA, validate_bootstrap

MAX_CLIP_BYTES = 128 * 1024 * 1024  # matches v148 clock/large-feed hotfix native reader
FIELDS = ('kind','time_ms','index','mobiles_upsert','mobiles_remove','items_upsert','items_remove','vitals_upsert')

def canonical(world, time, index):
    return json.loads(encode_line(project_world(world,time_ms=time,packet_index=index)))

def export_full(rpv, out, *, map_index):
    if type(map_index) is not int or not 0 <= map_index <= 5:
        raise ValueError('Explicit map index 0–5 required')
    s=ReplaySession(Path(rpv)); s.reset()
    if s.duration_ms <= 0: raise ValueError('Recording duration must be positive')
    initial=canonical(s.world,0,s.index)
    boot={'kind':'offline-world-bootstrap','schema':BOOTSTRAP_SCHEMA,'recording_sha256':s.sha256,
          'source_scene_schema':SCHEMA,'source_protocol_profile':'undetermined',
          'server_connection_required':False,'map_index':map_index,'time_ms':0,'packet_index':s.index,
          'world_sha256':hashlib.sha256(encode_line(initial)).hexdigest(),'world':initial,
          'limitations':['Map index is derived from recording snapshot','Historical client animation phases are not recorded']}
    validate_bootstrap(boot)
    boot_bytes=encode_line(boot); projection=SceneProjection(initial); events=[]
    reference=ReplaySession(Path(rpv)); checks=[]
    checkpoints=sorted({t for t in (0,6000,25000,45000,691000,s.duration_ms) if t<=s.duration_ms})
    next_check=0; cursor=s.index
    def check(t):
        expected=canonical(reference.seek(t),t,reference.index)
        actual=json.loads(encode_line(projection.snapshot(time_ms=t)))
        if actual != expected or cursor!=reference.index:
            raise ValueError(f'Normalized state parity failed at {t} ms')
        checks.append({'time_ms':t,'packet_index':cursor,'world_sha256':hashlib.sha256(encode_line(actual)).hexdigest()})
    for idx in range(s.index,len(s.events)):
        ev=s.events[idx]; t=ev['time_ms']
        while next_check<len(checkpoints) and checkpoints[next_check]<t:
            check(checkpoints[next_check]); next_check+=1
        if t>s.duration_ms: raise ValueError('Packet after declared recording duration')
        raw=s._raw[ev['raw_offset']:ev['raw_offset']+ev['packet_size']]
        delta=create_delta(s.world,raw,t,idx)
        projection.apply(delta); cursor=idx+1
        if raw[0] in (0x20,0x77):
            serial=int.from_bytes(raw[1:5],'big')
            delta['mobiles_upsert']=[dataclasses.asdict(s.world.mobiles[serial])]
        if raw[0] in (0x78,0x1a,0x2e):
            mobs,items=affected_entities(s.world,raw)
            delta['mobiles_upsert']=[dataclasses.asdict(s.world.mobiles[k]) for k in sorted(mobs) if k in s.world.mobiles]
            delta['items_upsert']=[dataclasses.asdict(s.world.items[k]) for k in sorted(items) if k in s.world.items]
        keep={k:delta[k] for k in FIELDS}; keep['packet_id']=raw[0]
        if raw[0]==0x97:
            if len(raw)!=2: raise ValueError('Unexpected 0x97 packet length')
            keep['forced_direction']=raw[1]
        if initial['player_serial'] in keep['mobiles_remove']:
            raise ValueError('Recording removes the player: unsupported by current native importer')
        events.append(keep)
    while next_check<len(checkpoints):
        check(checkpoints[next_check]); next_check+=1
    payload={'schema':'offline-rpv-native-clip/1','start_ms':0,'end_ms':s.duration_ms,
             'initial_packet_index':s.index,'bootstrap_sha256':hashlib.sha256(boot_bytes).hexdigest(),'events':events}
    clip_bytes=encode_line(payload)
    if len(clip_bytes)>MAX_CLIP_BYTES: raise ValueError('Prepared feed exceeds native reader 128 MiB limit')
    report={'recording_sha256':s.sha256,'start_ms':0,'end_ms':s.duration_ms,'initial_packet_index':s.index,
            'packet_count':len(events),'original_packet_count':len(s.events),'forced_directions':sum(e['packet_id']==0x97 for e in events),
            'bootstrap_sha256':payload['bootstrap_sha256'],'clip_sha256':hashlib.sha256(clip_bytes).hexdigest(),
            'clip_bytes':len(clip_bytes),'normalized_checkpoint_parity':checks,'map_index':map_index,
            'native_rendering_validated':False,'absolute_mobile_updates_preserved':True}
    out=Path(out); out.mkdir(parents=True,exist_ok=True)
    for name,data in [('bootstrap.json',boot_bytes),('clip.json',clip_bytes),('report.json',encode_line(report))]:
        tmp=out/(name+'.tmp'); tmp.write_bytes(data); tmp.replace(out/name)
    return report

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('rpv',type=Path); p.add_argument('output',type=Path); p.add_argument('--map-index',required=True,type=int,choices=range(6)); a=p.parse_args()
    print(json.dumps(export_full(a.rpv,a.output,map_index=a.map_index),indent=2))

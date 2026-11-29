"""Export a bounded, packet-timestamped gameplay test for the native client."""
import argparse, hashlib, json
from pathlib import Path
from rpv_player_core_v53 import ReplaySession
from rpv_classicuo_feed_v55 import encode_line, project_world
from rpv_classicuo_scene_v56 import create_delta, affected_entities, SceneProjection
import dataclasses


def export_clip(rpv, bootstrap, output, end=45000):
    s=ReplaySession(rpv)
    b=Path(bootstrap).read_bytes(); boot=json.loads(b)
    start=boot['time_ms']; s.seek(start)
    assert 0<=start<end<=s.duration_ms
    initial=json.loads(encode_line(project_world(s.world,time_ms=start,packet_index=s.index)))
    assert initial==boot['world'], 'bootstrap does not match source RPV'
    initial_index=s.index; projection=SceneProjection(initial)
    events=[]; packet_count=0; movement=0
    for idx in range(s.index,len(s.events)):
        ev=s.events[idx]; t=ev['time_ms']
        if t>end: break
        raw=s._raw[ev['raw_offset']:ev['raw_offset']+ev['packet_size']]
        delta=create_delta(s.world,raw,t,idx)
        # Validate exact canonical scene state, including unused effects and chat.
        projection.apply(delta); packet_count+=1
        # Refresh known records on incoming visibility/object packets, even if
        # unchanged in the canonical model: native World may have culled them.
        if raw[0] in (0x78,0x1a,0x2e):
            mobs,items=affected_entities(s.world,raw)
            delta['mobiles_upsert']=[dataclasses.asdict(s.world.mobiles[k]) for k in sorted(mobs) if k in s.world.mobiles]
            delta['items_upsert']=[dataclasses.asdict(s.world.items[k]) for k in sorted(items) if k in s.world.items]
        keep={k:delta[k] for k in ('kind','time_ms','index','mobiles_upsert','mobiles_remove','items_upsert','items_remove','vitals_upsert')}
        movement+=sum(1 for m in keep['mobiles_upsert'] if m['serial']==s.world.player_serial)
        events.append(keep)
    independent=ReplaySession(rpv); independent.seek(end)
    expected=json.loads(encode_line(project_world(independent.world,time_ms=end,packet_index=independent.index)))
    assert json.loads(encode_line(projection.snapshot(time_ms=end)))==expected
    assert initial_index+packet_count==independent.index
    payload={'schema':'offline-rpv-native-clip/1','start_ms':start,'end_ms':end,'initial_packet_index':initial_index,'bootstrap_sha256':hashlib.sha256(b).hexdigest(),'events':events}
    data=encode_line(payload); Path(output).write_bytes(data)
    report={'start_ms':start,'end_ms':end,'packet_count':packet_count,'player_upserts':movement,'final_packet_index':independent.index,'final_world_parity':True,'clip_sha256':hashlib.sha256(data).hexdigest()}
    return report

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('rpv',type=Path);p.add_argument('bootstrap',type=Path);p.add_argument('output',type=Path);p.add_argument('--end-ms',type=int,default=45000);a=p.parse_args();print(json.dumps(export_clip(a.rpv,a.bootstrap,a.output,a.end_ms),indent=2))

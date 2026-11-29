"""Opt-in v65-compatible generalized XYZ endpoint preview, not a historical animation engine.
Keep the repaired v71 feed untouched. Replace presentation endpoints only within
v85's XYZ endpoint-matched intervals. Explicitly mark each original 0x97 and
synthetic presentation update. No imported position is represented as a raw
absolute packet in provenance. Untested in native Windows runtime.
"""
import argparse, copy, collections, hashlib, json
from pathlib import Path
from rpv_movement_reconstruction_v71 import write,digest
from offline_rpv import DIRECTIONS

MATCHED={'position_endpoint','paired_teleport_departure'}

def prepare(base,raw,boot,entries):
    out=copy.deepcopy(base);player=boot['world']['player_serial'];counts=collections.Counter();prev=None
    if len(base['events'])!=len(raw['events']):raise ValueError('mismatched event count')
    initial=base['initial_packet_index'];ids=set()
    for q in entries:
        index=q['index'];source=q['source'];xyz=tuple(q['xyz']);d=q['direction']&7
        if index in ids:raise ValueError('duplicate timeline index')
        ids.add(index)
        if source=='bootstrap':prev=xyz;continue
        e=out['events'][index-initial];orig=raw['events'][index-initial]
        if (e['index'],e['time_ms'])!=(index,q['time_ms']) or (e['index'],e['time_ms'])!=(orig['index'],orig['time_ms']):raise ValueError('timeline mismatch')
        if source=='absolute_packet':
            if orig['packet_id'] not in (0x20,0x77,0x78) or e['packet_id']!=orig['packet_id']:raise ValueError('invalid absolute opcode')
            ms=[m for m in e['mobiles_upsert'] if m['serial']==player]
            if len(ms)!=1 or tuple(ms[0][k] for k in 'xyz')!=xyz or ms[0]['direction']!=q['direction']:raise ValueError('lost absolute coordinate')
            counts['absolute_preserved']+=1;prev=xyz;continue
        if source!='ack_prediction' or orig['packet_id']!=0x97 or orig.get('forced_direction')!=q['raw_direction'] or e.get('forced_direction')!=q['raw_direction'] or e.get('recorded_packet_id',e['packet_id'])!=0x97:raise ValueError('invalid directional event')
        if q['interval'] not in MATCHED:
            # Prior experimental OBS overrides must not survive in unmatched regions.
            if e['packet_id']!=0x97:raise ValueError('unmatched event unexpectedly overridden')
            counts['fallback']+=1;prev=xyz;continue
        if prev is None:raise ValueError('missing starting position')
        delta=tuple(b-a for a,b in zip(prev,xyz))
        if delta!=(0,0,0) and delta[:2]!=DIRECTIONS[d]:raise ValueError(f'non-directional prediction at {index}')
        m=[m for m in e['mobiles_upsert'] if m['serial']==player]
        if len(m)!=1:raise ValueError('expected one local player snapshot')
        # v65 importer supports authoritative mobile updates through 0x20. Keep
        # the actual packet id and direction in metadata, and do not invent time.
        e['recorded_packet_id']=0x97;e['presentation_provenance']='v86_ack_xyz_endpoint_matched_prediction_not_raw_absolute';e['packet_id']=0x20
        m[0].update(x=xyz[0],y=xyz[1],z=xyz[2],direction=d)
        counts['preview_commands']+=1;counts['preview_turns' if xyz==prev else 'preview_steps']+=1
        prev=xyz
    if counts['preview_commands']+counts['fallback']!=sum(e['packet_id']==0x97 for e in raw['events']):raise ValueError('missing directional events')
    # Original packet order and all non-player mutations must remain identical.
    for a,b,r in zip(base['events'],out['events'],raw['events']):
        if (b['index'],b['time_ms'],b.get('recorded_packet_id',b['packet_id']))!=(r['index'],r['time_ms'],r['packet_id']):raise ValueError('original packet identity changed')
        if a!=b:
            if b.get('presentation_provenance')!='v86_ack_xyz_endpoint_matched_prediction_not_raw_absolute':raise ValueError('unexpected event change')
            for key in ('items_upsert','items_remove','mobiles_remove','vitals_upsert'):
                if a[key]!=b[key]:raise ValueError('unexpected non-position mutation')
            if [m for m in a['mobiles_upsert'] if m['serial']!=player]!=[m for m in b['mobiles_upsert'] if m['serial']!=player]:raise ValueError('remote mobile mutation')
    return out,dict(counts)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ('original','v71','v85','output'):p.add_argument(k,type=Path)
    a=p.parse_args();a.output.mkdir(parents=True,exist_ok=True)
    bootpath=a.original/'bootstrap.json';boot=json.loads(bootpath.read_text());raw=json.loads((a.original/'clip.json').read_text());base=json.loads((a.v71/'clip_anchor_repaired.json').read_text());report=json.loads((a.v85/'report.json').read_text())
    if boot['recording_sha256']!=report['recording_sha256'] or raw['bootstrap_sha256']!=base['bootstrap_sha256'] or raw['bootstrap_sha256']!=digest(bootpath):raise ValueError('recording identity mismatch')
    out,stats=prepare(base,raw,boot,json.loads((a.v85/'position_timeline.json').read_text()));path=a.output/'clip_xyz_preview.json';write(path,out)
    if path.stat().st_size>64*1024*1024:raise ValueError('native reader size limit exceeded')
    rep=dict(recording_sha256=boot['recording_sha256'],clip_sha256=digest(path),bootstrap_sha256=digest(bootpath),clip_bytes=path.stat().st_size,packet_count=len(out['events']),**stats,native_runtime_verified=False,limitations=['Experimental only; native v65 can snap to reconstructed XYZ but does not reconstruct historical sub-tile animation.','Only endpoint-matched intervals changed. Unmatched commands use legacy pathfinder.','Packet IDs relabeled in presentation layer only; original ID and direction retained.','Not verified with Windows or real native rendering.'])
    write(a.output/'native_preview_report.json',rep);print(json.dumps(rep,indent=2))
if __name__=='__main__':main()

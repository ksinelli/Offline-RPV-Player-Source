"""Build a non-rendering movement intent contract from the checked v86 preview.
An acknowledgement's timestamp is an event time, not an animation start or end.
No run flag, pixel phase, duration, interpolation, or novel position is inferred.
"""
import argparse,collections,hashlib,json
from pathlib import Path
from offline_rpv import DIRECTIONS
from rpv_native_preview_v86 import MATCHED

def build(timeline,clip,player):
    prev=None;out=[];segment=0;last_index=None;last_time=-1;known=False
    for q in timeline:
        i,t=q['index'],q['time_ms'];source=q['source'];pos=tuple(q['xyz']);d=q['direction']&7
        if last_index is not None and (i<=last_index or t<last_time):raise ValueError('timeline order')
        last_index,last_time=i,t
        if source=='bootstrap':
            if prev is not None:raise ValueError('unexpected bootstrap')
            kind='bootstrap';known=True
        else:
            if prev is None:raise ValueError('missing bootstrap')
            e=clip['events'][i-clip['initial_packet_index']]
            if (e['index'],e['time_ms'])!=(i,t):raise ValueError('event mismatch')
            op=e.get('recorded_packet_id',e['packet_id'])
            if source=='absolute_packet':
                if op not in (0x20,0x77,0x78):raise ValueError('absolute opcode')
                kind='absolute_sync';segment+=1;known=True
            elif source=='ack_prediction' and op==0x97:
                if e.get('forced_direction')!=q['raw_direction']:raise ValueError('direction mismatch')
                if q['interval'] in MATCHED:
                    if not known:raise ValueError('preview without reliable start')
                    dx,dy,dz=(b-a for a,b in zip(prev,pos));kind='turn' if (dx,dy,dz)==(0,0,0) else 'step'
                    if kind=='step' and (dx,dy)!=DIRECTIONS[d]:raise ValueError('non-adjacent step')
                    if e.get('presentation_provenance')!='v86_ack_xyz_endpoint_matched_prediction_not_raw_absolute':raise ValueError('missing provenance')
                else:
                    kind='legacy_unresolved';known=False
            else:raise ValueError('unknown event')
            if kind!='legacy_unresolved':
                ms=[m for m in e['mobiles_upsert'] if m['serial']==player]
                if len(ms)!=1 or tuple(ms[0][k] for k in 'xyz')!=pos:raise ValueError('preview endpoint mismatch')
        out.append(dict(index=i,time_ms=t,action=kind,segment=segment,direction=d,endpoint_xyz=list(pos) if known else None,from_xyz=list(prev) if kind in ('step','turn') else None,recorded_direction=q.get('raw_direction'),interval=q.get('interval'),run_mode=None,animation_start_ms=None,animation_end_ms=None,phase=None))
        prev=pos
    return out

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('timeline',type=Path);p.add_argument('preview',type=Path);p.add_argument('bootstrap',type=Path);p.add_argument('output',type=Path);a=p.parse_args();a.output.mkdir(parents=True,exist_ok=True);clip=json.loads(a.preview.read_text());boot=json.loads(a.bootstrap.read_text());rows=build(json.loads(a.timeline.read_text()),clip,boot['world']['player_serial']);counts=dict(collections.Counter(q['action'] for q in rows));(a.output/'movement_intents.json').write_text(json.dumps(dict(schema='offline-rpv-movement-intents/1',recording_sha256=boot['recording_sha256'],preview_sha256=hashlib.sha256(a.preview.read_bytes()).hexdigest(),counts=counts,events=rows),separators=(',',':'))+'\n');print(counts)
if __name__=='__main__':main()

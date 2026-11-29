"""Opt-in sprite-only diagnostic, expanding intervals up to verified direction changes.
Local probable-run assumption remains recording-specific. No timing or world mutation.
"""
import collections, hashlib, json
from pathlib import Path
from rpv_inferred_locomotion_v113 import compile_rows as local_base, eligible as local_ok, xyz as local_xyz, RECORDING, PERIOD
from rpv_remote_locomotion_v110 import xyz
from rpv_presentation_v109 import CLIP_SHA
ROOT=Path(__file__).resolve().parents[1]; A=ROOT/'analysis'; OUT=A/'movement_reconstruction_v114'
LOCAL_SCHEMA='offline-rpv-local-corner-hypothesis/1'
LOCAL_PROVENANCE='probable_always_run_user_recollection_corner_preview_100ms_not_historical'

def appearance(m): return (m['body'],m['flags'],m.get('hue'),tuple(sorted(m['equipment'].items())))
def actor(e,s):
    ms=[m for m in e['mobiles_upsert'] if m['serial']==s]
    return ms[0] if len(ms)==1 else None

def stable_between(events,i,j,serial,m):
    for v in events[i+1:j]:
        if serial in v['mobiles_remove'] or (v.get('recorded_animation') or {}).get('serial')==serial: return False
        for n in v['mobiles_upsert']:
            if n['serial']==serial and (appearance(n)!=appearance(m) or xyz(n)!=xyz(m) or n['direction']!=m['direction']):return False
    return True

def local_track(clip,manifest,evidence,player):
    base,rejected=local_base(clip,manifest,evidence,player); events=clip['events']; by={r['index']:r for r in evidence['rows']}; actions=manifest['events']; additions=[];stats=collections.Counter(); ending={r['next_index']:r for r in base}
    for a,b,c in zip(actions,actions[1:],actions[2:]):
        if (a['action'],b['action'],c['action'])!=('step','turn','step'):continue
        stats['candidate_triples']+=1
        i,j,k=(x['index'] for x in (a,b,c));t,u,v=(x['time_ms'] for x in (a,b,c))
        if not(a['segment']==b['segment']==c['segment'] and a['endpoint_xyz']==b['from_xyz']==b['endpoint_xyz']==c['from_xyz'] and a['direction']!=b['direction']==c['direction'] and t<u<v and v-t<=500):stats['continuity_rejected']+=1;continue
        if any(q not in by or 'walk' in by[q]['visual_mode_observations'] for q in (i,k)):stats['mode_rejected']+=1;continue
        aa,bb,cc=(actor(events[q],player) for q in (i,j,k))
        if not all(m is not None and local_ok(m) and events[q].get('recorded_packet_id')==151 and local_xyz(m)==x['endpoint_xyz'] and m['direction']&7==x['direction'] for m,q,x in zip((aa,bb,cc),(i,j,k),(a,b,c))) or not appearance(aa)==appearance(bb)==appearance(cc):stats['profile_rejected']+=1;continue
        if not stable_between(events,i,j,player,aa) or not stable_between(events,j,k,player,bb):stats['barrier_rejected']+=1;continue
        p=ending.get(i);origin=p['origin_ms'] if p is not None and p['end_ms']==t else t
        additions.append(dict(serial=player,start_ms=t,end_ms=u,index=i,next_index=j,origin_ms=origin,xyz=a['endpoint_xyz'],body=400,direction=a['direction'],mode_evidence='observed_run' if by[i]['visual_mode_observations'].get('run') else 'probable_user_recollection_only',supporting_step_index=k))
    rows=sorted(base+additions,key=lambda r:r['start_ms']);validate(rows)
    return rows,additions,dict(stats)

def validate(rows):
    for r in rows:
        assert 0<=r['origin_ms']<=r['start_ms']<r['end_ms']<=r['start_ms']+500 and r['index']<r['next_index']
    for a,b in zip(rows,rows[1:]):
        if a['serial']==b['serial'] and (a['end_ms']>b['start_ms'] or a['next_index']>b['index']):raise ValueError('overlapping windows')

def write(track,name,rows,added,stats):
    f=OUT/name;f.write_text(json.dumps(dict(track,rows=rows),separators=(',',':'))+'\n');return dict(windows=len(rows),added=len(added),duration_ms=sum(r['end_ms']-r['start_ms'] for r in rows),added_ms=sum(r['end_ms']-r['start_ms'] for r in added),actors=len({r['serial'] for r in rows}),stats=stats,sha256=hashlib.sha256(f.read_bytes()).hexdigest())

def main():
    p=A/'movement_reconstruction_v108/clip_status_text.json';raw=p.read_bytes();assert hashlib.sha256(raw).hexdigest()==CLIP_SHA
    clip=json.loads(raw);snap=json.loads((A/'classicuo_full_v66/bootstrap.json').read_bytes());manifest=json.loads((A/'movement_reconstruction_v87/movement_intents.json').read_bytes());ev=json.loads((A/'movement_reconstruction_v112/local_mode_evidence.json').read_bytes());player=snap['world']['player_serial'];OUT.mkdir(exist_ok=True)
    common=dict(clip_sha256=CLIP_SHA,duration_ms=clip['end_ms'],player_serial=player); l,la,ls=local_track(clip,manifest,ev,player)
    report=dict(local=write(dict(common,schema=LOCAL_SCHEMA,provenance=LOCAL_PROVENANCE,recording_sha256=RECORDING,always_run_preference=None,candidate_period_ms=PERIOD,user_recollection='very_likely_not_certain'),'local_corner_track.json',l,la,ls),limitations=['Opt-in hypothesis; 100ms local and 62ms remote clocks are not verified historical timing','Only unarmed nonwar human bodies; no animation during explicit local turns','No coordinates or feed changes; no interpolation','Native source not compiled'])
    (OUT/'report.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report,indent=2))
if __name__=='__main__':main()

"""Compile sparse observed local frame holds. No mode/clock extrapolation."""
import bisect,hashlib,json,math
from pathlib import Path
from rpv_local_robe_recognition_v111 import qualify
from rpv_presentation_v109 import CLIP_SHA
ROOT=Path(__file__).resolve().parents[1]; A=ROOT/'analysis'; OUT=A/'movement_reconstruction_v111'
SCHEMA='offline-rpv-local-observed-sprites/1'; PROVENANCE='sparse_robe_observations_estimated_clock_not_historical_schedule'
def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def usable(r):return qualify(r) and r['frame_margin']>=.05 and r['packet_action']=='step' and r['best']['group']==2

def compile_rows(observations,manifest,clip,player):
    if observations['recording_sha256']!=manifest['recording_sha256']:raise ValueError('recording mismatch')
    actions=manifest['events'];by={r['index']:i for i,r in enumerate(actions)};events=clip['events'];out=[];rejected=0
    for w in observations['windows']:
        for a,b in zip(w['rows'],w['rows'][1:]):
            if not (usable(a) and usable(b) and 25<=b['obs_ms']-a['obs_ms']<=40 and a['packet_index']==b['packet_index'] and all(a['best'][k]==b['best'][k] for k in ('direction','group','frame'))):continue
            i=a['packet_index'];p=by[i];action=actions[p];e=events[i];next_i=actions[p+1]['index'] if p+1<len(actions) else len(events);next_t=events[next_i]['time_ms'] if next_i<len(events) else clip['end_ms'];lo=math.ceil(a['estimated_rpv_ms']);hi=math.floor(b['estimated_rpv_ms'])
            local=[m for m in e['mobiles_upsert'] if m['serial']==player]
            if len(local)!=1:rejected+=1;continue
            m=local[0];xyz=[m[k] for k in 'xyz'];direction=a['best']['direction']
            if not (e['index']==i and e['packet_id']==32 and e.get('recorded_packet_id')==151 and action['action']=='step' and action['endpoint_xyz']==xyz and m['body']==400 and m['direction']&7==direction and not m['flags']&0x40 and not set(m['equipment'])&{'1','2','25'} and e['time_ms']<=lo<hi<next_t and 0<=a['best']['frame']<10):rejected+=1;continue
            # Any intervening local delta/explicit animation is a barrier, even if it looks innocuous.
            last=bisect.bisect_right([x['time_ms'] for x in events[i:next_i]],hi)+i
            if any(player in x['mobiles_remove'] or any(z['serial']==player for z in x['mobiles_upsert']) or (x.get('recorded_animation') or {}).get('serial')==player for x in events[i+1:last]):rejected+=1;continue
            out.append(dict(serial=player,start_ms=lo,end_ms=hi,index=i,next_index=next_i,xyz=xyz,body=400,direction=direction,group=2,frame=a['best']['frame'],first_obs_ms=a['obs_ms'],last_obs_ms=b['obs_ms']))
    out.sort(key=lambda r:r['start_ms'])
    if any(a['end_ms']>b['start_ms'] for a,b in zip(out,out[1:])):raise ValueError('overlapping observations')
    return out,rejected

def sample(rows,t,applied,serial,body,direction,xyz,explicit=False):
    i=bisect.bisect_right([r['start_ms'] for r in rows],t)-1
    if i<0 or explicit:return None
    r=rows[i]
    if not (r['start_ms']<=t<r['end_ms'] and r['index']<=applied<r['next_index'] and r['serial']==serial and r['body']==body and r['direction']==direction and r['xyz']==list(xyz)):return None
    return r['group'],r['frame']
def main():
    clip_path=A/'movement_reconstruction_v108/clip_status_text.json'; assert digest(clip_path)==CLIP_SHA
    obs_path=OUT/'robe_dense.json'; manifest_path=A/'movement_reconstruction_v87/movement_intents.json';obs,manifest,clip=(json.loads(p.read_text()) for p in (obs_path,manifest_path,clip_path));rows,rejected=compile_rows(obs,manifest,clip,523245)
    track=dict(schema=SCHEMA,provenance=PROVENANCE,clip_sha256=CLIP_SHA,recording_sha256=obs['recording_sha256'],duration_ms=clip['end_ms'],player_serial=523245,rows=rows);p=OUT/'local_observed_sprite_track.json';p.write_text(json.dumps(track,separators=(',',':'))+'\n');report=dict(observations=obs['summary'],windows=len(rows),distinct_steps=len({r['index'] for r in rows}),coverage_ms=sum(r['end_ms']-r['start_ms'] for r in rows),rejected_pairs=rejected,track_sha256=digest(p),evidence_sha256=digest(obs_path),manifest_sha256=digest(manifest_path));(OUT/'report.json').write_text(json.dumps(report,indent=2)+'\n');print(report)
if __name__=='__main__':main()
